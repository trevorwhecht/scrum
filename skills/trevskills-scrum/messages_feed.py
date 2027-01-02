#!/usr/bin/env python3
"""The phone connector's ready message list (job 3566): one run is one pass, which adds what is new to a saved 7-day
list of Trevor's texts, WhatsApp, OWA Instagram DMs and calls, so scrum_messages only reads a file.

Run by mcp_bridge.py from the messageManager repo, like send_queue.py:
  uv run python <this file> --store <path> [--fresh]
It puts its cwd first on sys.path and imports message_manager only inside functions. It sends nothing and marks nothing.

A pass is recent_activity.read_activity itself, with its source readers and its name lookup swapped for ones that start
from the saved list: texts, WhatsApp and calls are read again only from 24 h before that source's last good read,
Instagram at most once every 300 s (and on --fresh), and Contacts runs at most once, for a new person or names an hour
old. A source that cannot be read keeps its saved items and is listed in `unavailable`.

The store (0600, written through a 0600 temp file and os.replace, one flock on <store>.lock over the whole pass) holds
`sources` ({items, read_at, tried_at, failed} each), `names`, `names_at`, and what the connector serves: `since`,
`people`, `unavailable` and `as_of`. A failed pass leaves it as it was and prints only the error's class name, since its
message could hold someone's words.
"""
import argparse, contextlib, fcntl, json, logging, os, sys  # noqa: E401
from datetime import datetime, timedelta, timezone
from pathlib import Path

VERSION = 1
DAYS = 7
OVERLAP = timedelta(hours=24)  # read again each pass, for messages synced late, edited or deleted
INSTAGRAM_EVERY = timedelta(seconds=300)
NAMES_FOR = timedelta(hours=1)
READERS = {"text": "_texts", "whatsapp": "_whatsapp", "instagram": "_instagram", "calls": "_calls"}  # read_activity's order
MESSAGE_KEYS, CALL_KEYS = {"channel", "from", "at", "text"}, {"at", "direction", "answered"}


def _when(text):
    return datetime.fromisoformat(text).astimezone(timezone.utc) if text is not None else None


def _within(at, now, span) -> bool:
    """at is under span before now; never so for a time after now, which a clock set back leaves."""
    return at is not None and timedelta(0) <= now - at < span


def _empty():
    return {"sources": {n: {"items": [], "read_at": None, "tried_at": None, "failed": False} for n in READERS},
            "names": {}, "names_at": None}


def _source_ok(name, source) -> bool:
    keys = CALL_KEYS if name == "calls" else MESSAGE_KEYS
    _when(source["read_at"]), _when(source["tried_at"])
    return isinstance(source["failed"], bool) and all(
        isinstance(handle, str) and keys <= item.keys() and isinstance(item["at"], str) for handle, item in source["items"])


def _load(store):
    """The saved list, or an empty one when there is none or it is malformed."""
    try:
        saved = json.loads(store.read_bytes())
        _when(saved["names_at"])
        if (saved["version"] == VERSION and isinstance(saved["names"], dict)
                and all(_source_ok(n, saved["sources"][n]) for n in READERS)):
            return saved
    except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return _empty()


@contextlib.contextmanager
def _swapped(module, **new):
    old = {k: getattr(module, k) for k in new}
    for k, v in new.items():
        setattr(module, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(module, k, v)


def _source_reader(ra, name, source, now, fresh):
    """recent_activity's reader of this source, answering with the saved items and what is new, which it keeps in source."""
    read = getattr(ra, READERS[name])

    def merged(since, path):
        floor = ra._iso(since)
        source["items"] = [i for i in source["items"] if i[1]["at"] >= floor]
        if name == "instagram":
            if not fresh and _within(_when(source["tried_at"]), now, INSTAGRAM_EVERY):
                return source["items"]
            start = since
        else:
            last = _when(source["read_at"])
            start = max(since, min(last, now) - OVERLAP) if last else since
        source["tried_at"] = ra._iso(now)
        try:  # from a second earlier, then cut by `at` as the saved items are, so a row at the edge is in one part only
            new = read(start - timedelta(seconds=1) if start > since else since, path)
        except Exception:  # noqa: BLE001 - any failure is this source unread, listed as such; the others still count
            source["failed"] = True
            return source["items"]
        edge = ra._iso(start)
        source["items"] = [i for i in source["items"] if i[1]["at"] < edge] + [i for i in new if i[1]["at"] >= edge]
        source.update(read_at=source["tried_at"], failed=False)
        return source["items"]
    return merged


class _Names:
    """recent_activity's _name over saved names: Contacts is run at most once, and only for a name not saved or due."""

    def __init__(self, ra, state, now):
        self.key, self.look_up, self.contacts = ra._key, ra._name, ra.imessage._contacts_stdout
        self.saved, self.fresh = state["names"], _within(_when(state["names_at"]), now, NAMES_FOR)
        self.found, self.out, self.failed = {}, {}, False

    def stdout(self, args=()):
        if args not in self.out:
            try:
                self.out[args] = self.contacts(args) or None  # nobody's Contacts are empty: no output is a failed run
            except Exception:  # noqa: BLE001
                self.out[args] = None
            if self.out[args] is None:
                self.failed = True
        return self.out[args]

    def name(self, handle, *read):  # read: read_activity's cached Contacts read, over stdout above
        key = self.key(handle)
        if key in self.saved and self.fresh:
            self.found[key] = self.saved[key]
            return self.found[key]
        asked = self.look_up(handle, *read)
        if not self.failed:
            self.found[key] = asked
        elif key in self.saved:
            self.found[key] = self.saved[key]
        return self.found.get(key)  # a new person in a failed run is not kept, so the next pass asks again


def _write(store, temp, state):
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(state, f)
    os.replace(temp, store)


def run_pass(store, fresh=False, now=None) -> None:
    """One pass. now is read once the lock is held, so a pass that waited also has what came in the wait."""
    from message_manager.core import recent_activity as ra
    store = Path(store)
    store.parent.mkdir(parents=True, exist_ok=True)
    temp = store.with_name(store.name + ".tmp")
    with os.fdopen(os.open(store.with_name(store.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        temp.unlink(missing_ok=True)  # left by a killed pass
        try:
            now = now or datetime.now(timezone.utc)
            state = _load(store)
            sources, names = state["sources"], _Names(ra, state, now)
            readers = {READERS[n]: _source_reader(ra, n, sources[n], now, fresh) for n in READERS}
            with _swapped(ra, _name=names.name, **readers), _swapped(ra.imessage, _contacts_stdout=names.stdout):
                digest = ra.read_activity(days=DAYS, now=now)
            _write(store, temp, {
                "version": VERSION, "as_of": ra._iso(now), "since": digest["since"], "people": digest["people"],
                "unavailable": [{"source": n, "reason": ra.UNAVAILABLE_REASONS[n]} for n in READERS if sources[n]["failed"]],
                "sources": sources, "names": names.found,
                "names_at": state["names_at"] if names.fresh or names.failed else ra._iso(now)})
        finally:
            temp.unlink(missing_ok=True)


def main(argv=None) -> int:
    sys.path.insert(0, os.getcwd())
    ap = argparse.ArgumentParser(prog="messages_feed.py")
    ap.add_argument("--store", required=True, type=Path)
    ap.add_argument("--fresh", action="store_true", help="read Instagram too, however lately it was read")
    a = ap.parse_args(argv)
    try:
        run_pass(a.store, a.fresh)
    except Exception as e:  # noqa: BLE001 - never the message or a traceback
        print(f"messages_feed: {e.__class__.__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)  # messageManager's log lines may name a person
    sys.exit(main())
