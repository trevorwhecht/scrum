#!/usr/bin/env python3
"""Saves a photo of a defective garment under a name holding the order, color, size and defect.

  python3 defect_photo.py --order 560 --color "heather grey" --size M --defect hole [--file PATH]

Without --file it takes the image(s) of the newest message carrying one in Trevor's text thread with himself
(mcp_bridge's notify-to), sent within the last 60 minutes, read from the Messages database ($SCRUM_CHAT_DB).
Photos go under ~/Developer/defect-photos ($SCRUM_DEFECT_PHOTOS)."""
import os, shutil, sqlite3, time  # noqa: E401
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".tif", ".tiff", ".bmp"}
RECENT_SECONDS = 60 * 60
APPLE_EPOCH_OFFSET = 978307200  # 2001-01-01; chat.db stores nanoseconds since then
PACIFIC = ZoneInfo("America/Los_Angeles")


def photo_root() -> Path:
    return Path(os.environ.get("SCRUM_DEFECT_PHOTOS") or Path.home() / "Developer" / "defect-photos")


def _newest_self_photos():
    """(sources, sent_at) of the newest recent self-thread message carrying an image; a source is None when the
    database has no file name for it yet."""
    import mcp_bridge  # beside this file, so on sys.path when run as a script or by the connector
    handle = mcp_bridge.notify_to().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    path = Path(os.environ.get("SCRUM_CHAT_DB") or Path.home() / "Library" / "Messages" / "chat.db")
    since = int((time.time() - RECENT_SECONDS - APPLE_EPOCH_OFFSET) * 1_000_000_000)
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
    images = [row for row in rows if (row[3] or "").startswith("image/")
              or Path(row[2] or row[4] or "").suffix.lower() in IMAGE_EXTENSIONS]
    if not images:
        return [], None
    newest, date = images[0][0], images[0][1]
    sources = [Path(os.path.expanduser(row[2])) if row[2] else None for row in images if row[0] == newest]
    return sources, date / 1_000_000_000 + APPLE_EPOCH_OFFSET


def save_defect_photo(order: int, color: str, size: str, defect: str, file: str | None = None) -> list[str]:
    """The saved path(s)."""
    labels = [label.lower().replace(" ", "-") for label in (color, size, defect)]
    sources, taken_at = _newest_self_photos()
    folder = photo_root() / f"order-{order}"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(taken_at, PACIFIC).strftime("%Y-%m-%d-%H%M")
    base = "_".join([f"order-{order}", *labels, stamp])
    saved = []
    for number, source in enumerate(sources, 1):
        target = folder / f"{base}{'' if number == 1 else f'-{number}'}{source.suffix}"
        shutil.copyfile(source, target)
        saved.append(str(target))
    return saved
