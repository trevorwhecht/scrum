#!/usr/bin/env python3
"""The index behind notes_search in the running phone connector (mcp_bridge.py), so a search takes no walk of ~/Developer.

mcp_bridge.main() calls start(): it sets notes.INDEX, which notes.find() then asks, and starts a thread that runs this
file with --watch as a helper process. The helper lists every file notes.search() may show (notes.scan_files: the same
block, redaction and scrum/ rules as a direct search), reads and redacts the new and changed ones, and sends them over a
pipe; every EVERY seconds it looks again and sends only what changed. It is a process of its own because redacting the
whole tree holds Python's interpreter lock for a minute, and every other phone action would wait on that.

Index keeps, in memory only, each text compressed and its words in an SQLite FTS5 table that says which files hold a
word. A pass is shown only when it is complete, so a search never sees half of one; a pass that fails is dropped and the
last good one stays. The shop's own notes (notes.shop_files: the memory folder and the screenprint skill folder) are not
in it: they are looked at again on each search, so a note saved a second ago is found. Until the first pass is complete
a search answers from those alone and says so; if the first pass fails, notes.find() walks the files as before.

Nothing is written to disk. Stdlib only."""
import collections, os, pickle, re, select, sqlite3, subprocess, sys, threading, zlib  # noqa: E401
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402
import mcp_bridge  # noqa: E402
import notes  # noqa: E402

EVERY = 35  # seconds between two looks at the files; a look takes seconds, so a change shows within a minute
RETRY = 20  # seconds before a helper that ended is started again
BREAKS = re.compile(r"[\W_]+")  # what splits words in mcp_bridge.words()

Doc = collections.namedtuple("Doc", "path packed")  # packed: the zlib-compressed text a reply may show


def stamp(real):
    """What changes when a file does, or None when it cannot be looked at."""
    try:
        st = os.stat(real)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino, st.st_ctime_ns


class Query:
    """The words of one search, matched as mcp_bridge.words() and mcp_bridge.matches() split them."""

    def __init__(self, query):
        self.words = mcp_bridge.words(query)
        self.must = mcp_bridge.words(clean(str(query)))
        self.need = len(self.must) if len(self.must) <= 2 else len(self.must) - 1
        one = "|".join(re.escape(w) for w in sorted(self.words, key=len, reverse=True))
        self.word = re.compile(rf"(?<![^\W_])(?:{one})(?![^\W_])")
        self.line = re.compile(self.word.pattern + r"[^\n]*")

    def in_path(self, path):
        return len(set(self.word.findall(path.lower())))

    def line_count(self, text):
        return sum(1 for _ in self.line.finditer(text.lower()))

    def lines(self, text):
        out = []
        for line in text.split("\n"):
            if self.words & mcp_bridge.words(line):
                out.append(notes.clip(line.strip(), self.words))
                if len(out) == notes.LINES_MAX:
                    break
        return out


def clean(text):
    """`text` without the phone tag, whose words match nothing (mcp_bridge.matches)."""
    return board.PHONE_MARK_RE.sub("", text).replace("(via phone chat)", "")


class Scanner:
    """Looks at the files and says what changed since the last complete look, as frames for Index.apply()."""

    def __init__(self):
        self.known = {}  # path: (real, secret, stamp or None when it could not be read yet)
        self.order = None

    def frames(self):
        """("doc", path, compressed text, words) of each new or changed file, then ("end", every path in search order,
        or None when that is as last time). What was sent counts as known only once the end was taken."""
        dev = notes.dev_root()
        if dev.exists():
            os.listdir(dev)  # a folder macOS will not let us list raises here, instead of looking empty
        known, order = {}, []
        for path, real, secret in notes.scan_files():
            old, now = self.known.get(path), stamp(real)
            order.append(path)
            if old and old[:2] == (real, secret) and old[2] == now:
                known[path] = old
                continue
            text = notes.scan_text(real, secret)
            if text is None:  # unreadable now: the last text stays, a file never read is found by its path
                known[path] = (real, secret, None)
                if old and old[:2] == (real, secret):
                    continue
            else:
                known[path] = (real, secret, now)
            text = "\n".join((text or "").splitlines())
            yield ("doc", path, zlib.compress(text.encode("utf-8", "surrogatepass"), 1),
                   BREAKS.sub(" ", clean(f"{path}\n{text}").lower()).encode("utf-8", "replace").decode())
        yield ("end", None if order == self.order else order)
        self.known, self.order = known, order


class Index:
    def __init__(self):
        self.lock = threading.Lock()  # for the table and the swap of docs, never held while texts are read
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.db.execute("CREATE VIRTUAL TABLE f USING fts5(t, content='', contentless_delete=1, detail=none, "
                        "tokenize='unicode61 remove_diacritics 0')")
        self.ids, self.docs = {}, {}  # path: row id, and row id: (place in search order, Doc), of the last complete pass
        self.next = 1
        self.ready, self.failed = threading.Event(), False
        self.scanner = Scanner()
        self.shop = {}  # (path, secret): (stamp, text, its words) of the shop's own notes
        self.stopped, self.helper = threading.Event(), None

    def refresh(self):
        """One look at the files in this process."""
        frames = self.scanner.frames()
        self.apply(frames)
        next(frames, None)  # past the end frame, where the scanner notes what was taken

    def apply(self, frames):
        """Take one pass, up to its end frame. It counts only when complete: any failure leaves the last one as it was."""
        new = {}  # path: (row id, Doc)
        try:
            for kind, *rest in frames:
                if kind == "doc":
                    path, packed, text = rest
                    with self.lock:
                        self.db.execute("INSERT INTO f(rowid, t) VALUES (?, ?)", (self.next, text))
                        new[path], self.next = (self.next, Doc(path, packed)), self.next + 1
                elif kind == "end":
                    self.swap(new, rest[0])
                    return
                else:
                    raise RuntimeError(rest[0])
            raise EOFError("the look at the files ended early")
        except BaseException:
            self.drop([n for n, _doc in new.values()])
            self.failed = not self.ready.is_set()
            raise

    def swap(self, new, order):
        docs, ids = {}, {}
        for place, path in enumerate(self.ids if order is None else order):
            n, doc = new[path] if path in new else (self.ids[path], self.docs[self.ids[path]][1])
            docs[n], ids[path] = (place, doc), n
        with self.lock:
            gone, self.docs, self.ids = [n for n in self.docs if n not in docs], docs, ids
        new.clear()
        self.failed = False
        self.ready.set()
        self.drop(gone)

    def drop(self, rows):
        for i in range(0, len(rows), 500):
            with self.lock:
                self.db.executemany("DELETE FROM f WHERE rowid = ?", [(n,) for n in rows[i:i + 500]])

    def candidates(self, query):
        """[(place, Doc)] of the indexed files holding enough of the query's words."""
        count, odd = collections.Counter(), []
        with self.lock:
            docs = self.docs
            for w in query.must:
                if max(w) < "\u0250":
                    count.update(n for n, in self.db.execute("SELECT rowid FROM f WHERE f MATCH ?", (f'"{w}"',)))
                else:  # a letter SQLite may split words at: that word is looked for in the texts
                    odd.append(w)
        if not odd:
            return [docs[n] for n, c in count.items() if c >= query.need and n in docs]
        return [d for n, d in docs.items() if count[n] + len(odd) >= query.need and count[n] + len(
            query.must.intersection(odd) & mcp_bridge.words(clean(f"{d[1].path}\n{unpack(d[1])}"))) >= query.need]

    def shop_docs(self):
        """[(path, text, words)] of the shop's own notes as they are now; one is read again only when it changed."""
        old, new, out = self.shop, {}, []
        for path, real, secret in notes.shop_files():
            now, had = stamp(real), old.get((path, secret))
            if had is None or had[0] != now:
                text = notes.scan_text(real, secret)
                if text is None:  # unreadable now: the last text stays, under a stamp no file has, so the next search reads it
                    now, text = (), had[1] if had else ""
                text = "\n".join(text.splitlines())
                had = (now, text, mcp_bridge.words(clean(f"{path}\n{text}")))
            new[path, secret] = had
            out.append((path, had[1], had[2]))
        self.shop = new
        return out

    def search(self, query):
        """(what notes.search() would return, whether files are still missing because no pass is complete yet)."""
        partial, q, hits = not self.ready.is_set(), Query(query), []
        for path, text, words in self.shop_docs():
            if q.must and len(q.must & words) >= q.need:
                hits.append(((False, not notes.is_md(path), -q.in_path(path), -q.line_count(text)), path, text))
        hits.sort(key=lambda h: h[0])
        groups = collections.defaultdict(list)
        for place, doc in self.candidates(q):
            groups[not notes.is_md(doc.path), -q.in_path(doc.path)].append((place, doc))
        for key in sorted(groups):  # a later group ranks below every file of this one, so it is read only when needed
            if len(hits) >= notes.SEARCH_MAX:
                break
            got = [(-q.line_count(unpack(doc)), place, doc) for place, doc in groups[key]]
            got.sort(key=lambda g: g[:2])
            hits += [(None, doc.path, unpack(doc)) for _n, _place, doc in got[:notes.SEARCH_MAX]]
        return [{"path": path, "lines": q.lines(text)} for _key, path, text in hits[:notes.SEARCH_MAX]], partial

    def run(self):
        """The thread of the running connector: one helper process, started again when it ends."""
        while not self.stopped.is_set():
            try:
                self.follow()
            except Exception as e:  # noqa: BLE001 - the last good pass stays, and the helper is started again
                sys.stderr.write(f"the notes index helper ended: {e.__class__.__name__}: {e}\n")
            self.stopped.wait(RETRY)

    def follow(self):
        self.helper = p = subprocess.Popen([sys.executable, str(HERE / "notes_index.py"), "--watch"],
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            while not self.stopped.is_set():
                try:
                    self.apply(received(p.stdout))
                except RuntimeError as e:  # the helper's own message about a failed look; it goes on
                    sys.stderr.write(f"the notes index kept its last files: {e}\n")
        finally:
            p.stdin.close()
            p.kill()
            p.wait()
            p.stdout.close()

    def stop(self):
        self.stopped.set()
        if self.helper:
            self.helper.kill()


def unpack(doc):
    return zlib.decompress(doc.packed).decode("utf-8", "surrogatepass")


def received(pipe):
    while True:
        yield pickle.load(pipe)  # from our own helper's pipe only


def watch(out, ask):
    """The helper process: a pass, then one every EVERY seconds, until the connector closes the pipe `ask`."""
    scanner = Scanner()
    while True:
        try:
            for frame in scanner.frames():
                pickle.dump(frame, out, pickle.HIGHEST_PROTOCOL)
        except Exception as e:  # noqa: BLE001 - said to the connector, which keeps its last good pass
            pickle.dump(("failed", f"{e.__class__.__name__}: {e}"), out, pickle.HIGHEST_PROTOCOL)
        out.flush()
        if select.select([ask], [], [], EVERY)[0]:
            return


def start():
    """Make the connector's index and the thread that keeps it; returns the index."""
    notes.INDEX = index = Index()
    threading.Thread(target=index.run, name="notes-index", daemon=True).start()
    return index


if __name__ == "__main__":
    if sys.argv[1:] != ["--watch"]:
        sys.exit("notes_index.py is run by the phone connector, with --watch")
    try:
        watch(sys.stdout.buffer, sys.stdin)
    except (BrokenPipeError, KeyboardInterrupt):  # the connector is gone: nobody to tell
        os._exit(0)
