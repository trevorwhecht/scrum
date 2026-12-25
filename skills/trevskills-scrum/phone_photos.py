#!/usr/bin/env python3
"""Search and view Trevor's iPhone photos, read-only, for the phone connector's photos_search and photos_view actions.

  uv run -q --with pymobiledevice3 --with pillow python phone_photos.py search '{"words": "lamp"}'
  uv run -q --with pymobiledevice3 --with pillow python phone_photos.py view '{"id": "<id from search>"}'

Prints exactly one JSON object: the result, or {"error": "<one sentence>"}."""
import asyncio, contextlib, math, os, re, sqlite3, struct, sys, tempfile, uuid  # noqa: E401
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)  # Photos.sqlite dates are seconds since this
MAX_RESULTS = 20
NEAR_METERS = 200
PROBE_SECONDS = 10
# psi.sqlite group categories. Place names run from most to least exact; 1000 is Home.
PLACE_CATEGORIES = (1, 1000, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14)
WORD_CATEGORIES = PLACE_CATEGORIES + (1203, 1500)  # also text found in the photo and scene labels
MAC_LIBRARY = "this Mac's Photos library"


class PhotoError(Exception):
    """One plain sentence for the chat."""


def library_path() -> Path:
    return Path(os.environ.get("SCRUM_PHOTOS_LIBRARY") or Path.home() / "Pictures" / "Photos Library.photoslibrary")


def _open_ro(path: Path) -> sqlite3.Connection:
    """path opened read-only. A WAL database with no -wal file beside it is opened immutable, so SQLite makes none."""
    frozen = "" if Path(f"{path}-wal").exists() else "&immutable=1"
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro{frozen}", uri=True)


class Source:
    def __init__(self, name, photos_db, labels_db, note=""):
        self.name, self.photos_db, self.labels_db, self.note = name, photos_db, labels_db, note

    def assets(self, where="", args=()):
        """(id, taken, latitude, longitude) of the photos that may be shown, newest first."""
        return self.photos_db.execute(
            "select ZUUID, ZDATECREATED, ZLATITUDE, ZLONGITUDE from ZASSET where ZKIND=0 "
            f"and ZDATECREATED is not null{where} order by ZDATECREATED desc", args).fetchall()

    def newest(self) -> str:
        rows = self.assets()
        return _taken(rows[0][1]).strftime("%Y-%m-%d") if rows else ""


def _labels(path: Path, opener):
    """psi.sqlite, Apple's labels and place names, or None when it is missing or unreadable."""
    if not path.exists():
        return None
    try:
        db = opener(path)
        db.text_factory = lambda raw: raw.decode("utf-8", "replace")
        db.execute("select 1 from groups limit 1").fetchall()
    except sqlite3.Error as e:
        _log(f"Apple's labels not read ({type(e).__name__}: {e})")
        return None
    return db


def _log(text: str) -> None:
    print(f"phone_photos: {text}", file=sys.stderr)


async def _phone_ready() -> bool:
    """False for an iPhone that has not trusted this Mac, so photos.py never waits on its Trust dialog."""
    try:
        from pymobiledevice3.lockdown import create_using_usbmux
    except ImportError:
        return True  # photos.pull imports it too, and says so
    lockdown = await asyncio.wait_for(create_using_usbmux(autopair=False), PROBE_SECONDS)
    return lockdown.paired


def _mac_source() -> Source:
    database = library_path() / "database"
    try:
        photos_db = _open_ro(database / "Photos.sqlite")
        photos_db.execute("select 1 from ZASSET limit 1").fetchall()
    except (OSError, sqlite3.Error) as e:
        raise PhotoError(f"Neither the iPhone nor {MAC_LIBRARY} could be read ({type(e).__name__}); macOS may need "
                         "Full Disk Access for python3.14.")
    return Source(MAC_LIBRARY, photos_db, _labels(database / "search" / "psi.sqlite", _open_ro),
                  "The iPhone was not reached over USB, so this is this Mac's Photos library, which may not hold "
                  "recent photos.")


@contextlib.contextmanager
def _source():
    """(source, temp folder) for one call. The folder and everything in it is removed on the way out."""
    with tempfile.TemporaryDirectory(prefix="phone-photos-") as folder:
        source = _mac_source()
        try:
            yield source, folder
        finally:
            for db in (source.photos_db, source.labels_db):
                if db:
                    db.close()


def _taken(seconds: float) -> datetime:
    return (APPLE_EPOCH + timedelta(seconds=seconds)).astimezone(PACIFIC)


def _day(name: str, value: str) -> date:
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise PhotoError(f"{name} must be a real date written YYYY-MM-DD.")


def _midnight(day: date) -> float:
    """The Pacific midnight that starts day, in Photos.sqlite seconds."""
    return (datetime(day.year, day.month, day.day, tzinfo=PACIFIC) - APPLE_EPOCH).total_seconds()


def _point(value: str):
    try:
        lat, lon = (float(part) for part in value.split(","))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError
    except ValueError:
        raise PhotoError("near must be a latitude and longitude written like 32.7207,-117.2307.")
    return lat, lon


def _located(lat, lon) -> bool:
    return lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180


def _meters(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(h))


def _asset_ids(labels) -> dict:
    """psi.sqlite asset row id -> the photo's id."""
    return {row: str(uuid.UUID(bytes=struct.pack("<qq", a, b))).upper()
            for row, a, b in labels.execute("select rowid, uuid_0, uuid_1 from assets")}


def _marks(values) -> str:
    return ",".join("?" * len(values))


def _matching(labels, ids, term: str, categories) -> set:
    """Ids of the photos with a name in categories that holds term, whatever its case."""
    term = term.casefold()
    groups = [row for row, text, plain in labels.execute(
        f"select rowid, content_string, normalized_string from groups where category in ({_marks(categories)})",
        categories) if term in (text or "").casefold() or term in (plain or "").casefold()]
    found = set()
    for start in range(0, len(groups), 500):
        chunk = groups[start:start + 500]
        found.update(ids.get(row) for (row,) in labels.execute(
            f"select assetid from ga where groupid in ({_marks(chunk)})", chunk))
    return found


def _places(labels, wanted) -> dict:
    """id -> Apple's most exact place name, for the ids in wanted."""
    if not labels or not wanted:
        return {}
    rows = {row: photo for row, photo in _asset_ids(labels).items() if photo in wanted}
    best = {}
    for row, category, text in labels.execute(
            "select ga.assetid, g.category, g.content_string from ga join groups g on g.rowid = ga.groupid "
            f"where ga.assetid in ({_marks(rows)}) and g.category in ({_marks(PLACE_CATEGORIES)})",
            (*rows, *PLACE_CATEGORIES)):
        name, rank = (text or "").rstrip("\0"), PLACE_CATEGORIES.index(category)
        if name and rank < best.get(rows[row], (len(PLACE_CATEGORIES), ""))[0]:
            best[rows[row]] = (rank, name)
    return {photo: name for photo, (_, name) in best.items()}


def _described(source, rows) -> list:
    places = _places(source.labels_db, {row[0] for row in rows})
    return [{"id": photo, "date": _taken(taken).strftime("%Y-%m-%d %H:%M"),
             "place": places.get(photo) or (f"{lat:.5f},{lon:.5f}" if _located(lat, lon) else "")}
            for photo, taken, lat, lon in rows]


def _filters(params: dict) -> dict:
    given = {name: params[name] for name in ("from", "to", "place", "words", "near") if params.get(name) is not None}
    for name, value in given.items():
        if not isinstance(value, str) or not value.strip():
            raise PhotoError(f"{name} is empty; leave it out to search without it.")
        given[name] = value.strip()
    for name in ("from", "to"):
        if name in given:
            given[name] = _day(name, given[name])
    if "near" in given:
        given["near"] = _point(given["near"])
    if "from" in given and "to" in given and given["from"] > given["to"]:
        raise PhotoError("from is after to.")
    return given


def search(params: dict) -> dict:
    """At most MAX_RESULTS photos matching every filter given (from, to, place, words, near), newest first."""
    given = _filters(params)
    with _source() as (source, _):
        where, args = "", []
        if "from" in given:
            where, args = where + " and ZDATECREATED >= ?", args + [_midnight(given["from"])]
        if "to" in given:
            where, args = where + " and ZDATECREATED < ?", args + [_midnight(given["to"] + timedelta(days=1))]
        rows = source.assets(where, args)
        if "near" in given:
            rows = [r for r in rows if _located(r[2], r[3]) and _meters(given["near"], r[2:4]) <= NEAR_METERS]
        if "words" in given or "place" in given:
            if not source.labels_db:
                raise PhotoError(f"Apple's labels are not there in {source.name} (psi.sqlite), so words and place "
                                 "cannot be searched; search by from, to or near instead.")
            ids = _asset_ids(source.labels_db)
            terms = [(word, WORD_CATEGORIES) for word in given.get("words", "").split()]
            if "place" in given:
                terms.append((given["place"], PLACE_CATEGORIES))
            for term, categories in terms:
                found = _matching(source.labels_db, ids, term, categories)
                rows = [r for r in rows if r[0] in found]
        return {"source": source.name, "newest": source.newest(), "note": source.note,
                "photos": _described(source, rows[:MAX_RESULTS])}
