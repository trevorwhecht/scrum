#!/usr/bin/env python3
"""Saves a photo of a defective garment under a name holding the order, garment, color, size and defect.

  python3 defect_photo.py --order 560 --garment tee --color "heather grey" --size M --defect hole [--file PATH]

A shirt Trevor says is fine (--fine, --defect optional) goes in the order's fine/ folder, apart from the vendor's photos.

Without --file it takes the image(s) of the newest message carrying one in Trevor's text thread with himself
(mcp_bridge's notify-to), sent within the last 60 minutes, read from the Messages database ($SCRUM_CHAT_DB).
Photos go under ~/Developer/defect-photos ($SCRUM_DEFECT_PHOTOS)."""
import argparse, contextlib, fcntl, filecmp, os, re, shutil, sqlite3, sys, tempfile, time  # noqa: E401
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".tif", ".tiff", ".bmp"}
IMAGE_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"II*\x00", b"MM\x00*", b"BM")  # JPEG, PNG, GIF, TIFF, BMP
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1"}
RECENT_SECONDS = 60 * 60
APPLE_EPOCH_OFFSET = 978307200  # 2001-01-01; chat.db stores nanoseconds since then
PACIFIC = ZoneInfo("America/Los_Angeles")


class DefectPhotoError(Exception):
    """Why nothing was saved and what to do about it."""

    def __init__(self, why):
        super().__init__(f"Nothing was saved: {why}")


def photo_root() -> Path:
    return Path(os.environ.get("SCRUM_DEFECT_PHOTOS") or Path.home() / "Developer" / "defect-photos")


def _newest_self_photos():
    """(sources, sent_at) of the newest recent self-thread message carrying an image; a source is None when the
    database has no file name for it yet."""
    import mcp_bridge  # beside this file, so on sys.path when run as a script or by the connector
    recipient = mcp_bridge.notify_to()
    if not recipient:
        raise DefectPhotoError("no recipient set: put Trevor's phone number or Apple ID in "
                               "~/.claude/trevskills-scrum/notify-to")
    handle = recipient.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    path = Path(os.environ.get("SCRUM_CHAT_DB") or Path.home() / "Library" / "Messages" / "chat.db")
    since = int((time.time() - RECENT_SECONDS - APPLE_EPOCH_OFFSET) * 1_000_000_000)
    try:
        connection = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True)
        try:
            rows = connection.execute(
                """
                SELECT m.ROWID, m.date, a.filename, a.mime_type, a.transfer_name
                FROM message m
                JOIN chat_message_join cmj ON cmj.message_id = m.ROWID
                JOIN chat c ON c.ROWID = cmj.chat_id
                JOIN message_attachment_join maj ON maj.message_id = m.ROWID
                JOIN attachment a ON a.ROWID = maj.attachment_id
                WHERE c.guid LIKE '%;-;' || ? ESCAPE '\\'
                  AND m.date >= ?
                  AND COALESCE(m.associated_message_type, 0) = 0
                ORDER BY m.date DESC, m.ROWID DESC, a.ROWID
                """, (handle, since)).fetchall()
        finally:
            connection.close()
    except sqlite3.Error as e:
        raise DefectPhotoError(f"the Messages database could not be read ({e}). Give the connector's Python Full Disk "
                               "Access (System Settings, Privacy & Security), then ask again") from None
    images = [row for row in rows if (row[3] or "").startswith("image/")
              or Path(row[2] or row[4] or "").suffix.lower() in IMAGE_EXTENSIONS]
    if not images:
        raise DefectPhotoError("no photo in your text thread with yourself in the last 60 minutes; text it to "
                               "yourself, then ask again")
    newest, date = images[0][0], images[0][1]
    sources = [Path(os.path.expanduser(row[2])) if row[2] else None for row in images if row[0] == newest]
    return sources, date / 1_000_000_000 + APPLE_EPOCH_OFFSET


def _size(source: Path) -> int:
    """The file's size, 0 when it is missing or cannot be read."""
    try:
        return source.stat().st_size if source.is_file() else 0
    except OSError:
        return 0


def _is_image(source: Path) -> bool:
    """A readable file with an image's name and first bytes."""
    if source.suffix.lower() not in IMAGE_EXTENSIONS or not _size(source):
        return False
    try:
        with open(source, "rb") as photo:
            head = photo.read(12)
    except OSError:
        return False
    return (head.startswith(IMAGE_SIGNATURES) or (head[:4] == b"RIFF" and head[8:] == b"WEBP")
            or (head[4:8] == b"ftyp" and head[8:] in HEIF_BRANDS))


def _copy(source: Path, target: Path) -> None:
    """Copies through a temporary file, so `target` only ever appears whole."""
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=".")
    os.close(descriptor)
    try:
        shutil.copyfile(source, temporary)
        if os.path.getsize(temporary) != source.stat().st_size:
            raise OSError("the copy is not the source's size")
        os.link(temporary, target)  # unlike a rename, fails when the name is taken
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextlib.contextmanager
def _one_save_at_a_time(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    with open(root / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _already_saved(source: Path, folder: Path, labelled: str) -> Path | None:
    """The file already holding this photo under these labels, None when the photo is new."""
    size = source.stat().st_size
    matches = [p for pile in ("order-*/order-*", "order-*/fine/order-*")
               for p in sorted(photo_root().glob(pile)) if p.stat().st_size == size and filecmp.cmp(source, p, shallow=False)]
    for match in matches:
        if match.parent == folder and match.name.startswith(labelled):
            return match
    if matches:
        raise DefectPhotoError(f"this photo is already saved as {matches[0]}. If this is another shirt, its photo has "
                               "not arrived yet; text it to yourself, then ask again")
    return None


def _free_name(folder: Path, base: str, extension: str) -> Path:
    number = 1
    while True:
        stem = base if number == 1 else f"{base}-{number}"
        if not any(p.stem == stem for p in folder.iterdir()):
            return folder / f"{stem}{extension}"
        number += 1


def save_defect_photo(order: int, garment: str, color: str, size: str, defect: str | None = None,
                      file: str | None = None, fine: bool = False) -> list[str]:
    """The saved path(s): one per image, the existing file for a photo already saved under these labels."""
    if type(order) is not int or order < 1:  # not isinstance: True is an int
        raise DefectPhotoError("order must be a whole number from 1 up; ask which order the shirt is on")
    if fine not in (None, True, False):
        raise DefectPhotoError("fine must be true or false; ask whether the shirt is fine or goes to the vendor")
    if fine and not defect:
        defect = "fine"
    labels = []
    for name, value in (("garment", garment), ("color", color), ("size", size), ("defect", defect)):
        label = re.sub(r"[^a-z0-9]+", "-", str("" if value is None else value).lower()).strip("-")
        if not label:
            raise DefectPhotoError(f"{name} is required, in letters or numbers; ask what it is")
        labels.append(label)
    if file is None:
        sources, taken_at = _newest_self_photos()
        if any(source is None or not _size(source) for source in sources):
            raise DefectPhotoError("the photo is not on the Mac yet; open Messages on the Mac or wait a minute, "
                                   "then ask again")
    else:
        source = Path(file).expanduser()
        if not _is_image(source):
            raise DefectPhotoError(f"{file} is missing or is not an image; give the path of the photo")
        sources, taken_at = [source], source.stat().st_mtime
    folder = photo_root() / f"order-{order}" / ("fine" if fine else "")
    stamp = datetime.fromtimestamp(taken_at, PACIFIC).strftime("%Y-%m-%d-%H%M")
    labelled = "_".join([f"order-{order}", *labels, ""])
    saved, written = [], []
    try:
        with _one_save_at_a_time(photo_root()):
            try:
                existing = [_already_saved(source, folder, labelled) for source in sources]  # every refusal before any write
                folder.mkdir(parents=True, exist_ok=True)
                for source, target in zip(sources, existing):
                    if target is None:
                        target = _free_name(folder, labelled + stamp, source.suffix)
                        _copy(source, target)
                        written.append(target)
                    saved.append(str(target))
            except OSError:
                for target in written:  # while the lock is held, so a waiting retry never finds a file about to go
                    target.unlink(missing_ok=True)
                raise
    except OSError as e:
        raise DefectPhotoError(f"the copy failed ({e}); check the Mac's disk and Full Disk Access, "
                               "then ask again") from None
    return saved


def main(argv=None):
    parser = argparse.ArgumentParser(description="Save a photo of a defective garment with the order.")
    parser.add_argument("--order", type=int, required=True)
    for label in ("--garment", "--color", "--size"):
        parser.add_argument(label, required=True)
    parser.add_argument("--defect", help="required unless --fine")
    parser.add_argument("--fine", action="store_true", help="he says the shirt is fine: keep it apart from the vendor's")
    parser.add_argument("--file", help="a photo on this Mac; default the newest one texted to yourself")
    args = parser.parse_args(argv)
    try:
        saved = save_defect_photo(args.order, args.garment, args.color, args.size, args.defect, args.file, args.fine)
    except DefectPhotoError as e:
        sys.exit(str(e))
    print("\n".join(saved))


if __name__ == "__main__":
    main()
