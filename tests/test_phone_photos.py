"""phone_photos.py: searching and viewing Trevor's iPhone photos, over a fake iPhone (a stand-in photos.py) or a fake
Mac Photos library built in a temp folder. Nothing here touches the real library, a real phone or the Photos app."""
import asyncio, base64, contextlib, io, json, os, shutil, sqlite3, struct, subprocess, sys, tempfile, types  # noqa: E401
import unittest, unittest.mock, uuid  # noqa: E401
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

SKILL = Path(__file__).resolve().parent.parent / "skills" / "trevskills-scrum"
sys.path.insert(0, str(SKILL))
import phone_photos  # noqa: E402

LA = ZoneInfo("America/Los_Angeles")
APPLE = datetime(2001, 1, 1, tzinfo=timezone.utc)
PHONE_READY = phone_photos._phone_ready  # the real probe; setUp replaces it

FAKE_PHOTOS_PY = '''
import json, os, shutil
async def phone():
    return "afc"
async def pull(w):
    if os.environ.get("FAKE_PHONE_FAILS"):
        raise ConnectionError("no device")
    print("pulled")
    os.makedirs(f"{w}/db", exist_ok=True)
    for name in ("Photos.sqlite", "psi.sqlite"):
        src = os.path.join(os.environ["FAKE_PHONE_DIR"], name)
        if os.path.exists(src):
            shutil.copy(src, f"{w}/db/{name}")
    json.dump({"cpl": {}, "meta": {}}, open(f"{w}/files.json", "w"))
async def best_copy(a, ph, files, u, out):
    src = os.path.join(os.environ["FAKE_PHONE_DIR"], u + ".jpg")
    if not os.path.exists(src):
        return None
    return shutil.copy(src, f"{out}/{u}.jpg")
'''

FAKE_OSASCRIPT = '''#!/bin/sh
# argv: -e <script> <media item id> <folder>
[ -n "$FAKE_EXPORT_FAILS" ] && exit 1
printf 'exported:%s' "$3" > "$4/IMG_0001.jpeg"
'''


def uid(n):
    return f"00000000-0000-4000-8000-{n:012d}"


def apple(*when):
    return (datetime(*when, tzinfo=LA) - APPLE).total_seconds()


def make_photos_db(path, assets):
    """assets: dicts with n, when (Pacific tuple), and optional lat, lon, kind, hidden, trashed, adjusted."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("create table if not exists ZASSET (ZUUID, ZDATECREATED, ZLATITUDE, ZLONGITUDE, ZKIND, ZTRASHEDSTATE, "
               "ZHIDDEN, ZDIRECTORY, ZFILENAME, ZADJUSTMENTSSTATE)")
    for a in assets:
        db.execute("insert into ZASSET values (?,?,?,?,?,?,?,?,?,?)",
                   (uid(a["n"]), apple(*a["when"]), a.get("lat", -180.0), a.get("lon", -180.0), a.get("kind", 0),
                    a.get("trashed", 0), a.get("hidden", 0), "A", uid(a["n"]) + ".jpeg", a.get("adjusted", 0)))
    db.commit()
    db.close()


def make_psi(path, groups):
    """groups: (category, text, [asset n])."""
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("create table groups (category INT, content_string TEXT, normalized_string TEXT)")
    db.execute("create table assets (uuid_0 INT, uuid_1 INT)")
    db.execute("create table ga (groupid INT, assetid INT, primary key (groupid, assetid))")
    rows = {}
    for category, text, numbers in groups:
        group = db.execute("insert into groups values (?,?,?)",
                           (category, text + "\0", text.lower().replace("ñ", "n") + "\0")).lastrowid
        for n in numbers:
            if n not in rows:
                rows[n] = db.execute("insert into assets values (?,?)",
                                     struct.unpack("<qq", uuid.UUID(uid(n)).bytes)).lastrowid
            db.execute("insert into ga values (?,?)", (group, rows[n]))
    db.commit()
    db.close()


class PhotosCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.library = self.root / "Test Library.photoslibrary"
        self.phone_dir = self.root / "phone"
        self.phone_dir.mkdir()
        self.skill = self.root / "skill"
        self.skill.mkdir()
        (self.skill / "photos.py").write_text(FAKE_PHOTOS_PY)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "osascript").write_text(FAKE_OSASCRIPT)
        (bin_dir / "osascript").chmod(0o755)
        self.env(SCRUM_PHOTOS_LIBRARY=str(self.library), SCRUM_PHOTOS_PY=str(self.root / "no-photos.py"),
                 FAKE_PHONE_DIR=str(self.phone_dir), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

        async def ready():
            return True
        self.patch(phone_photos, "_phone_ready", ready)  # never the real usbmux

    def env(self, **values):
        patch = unittest.mock.patch.dict(os.environ, values)
        patch.start()
        self.addCleanup(patch.stop)

    def patch(self, target, name, value):
        patch = unittest.mock.patch.object(target, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def mac(self, assets, groups=None):
        make_photos_db(self.library / "database" / "Photos.sqlite", assets)
        if groups is not None:
            make_psi(self.library / "database" / "search" / "psi.sqlite", groups)

    def phone(self, assets, groups=()):
        make_photos_db(self.phone_dir / "Photos.sqlite", assets)
        make_psi(self.phone_dir / "psi.sqlite", groups)
        self.env(SCRUM_PHOTOS_PY=str(self.skill / "photos.py"))

    def ids(self, **params):
        return [p["id"] for p in phone_photos.search(params)["photos"]]

    def local(self, relative, content):
        path = self.library / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def raw_jpeg(self):
        """Hand view's file back untouched, so a test reads which file was picked."""
        self.patch(phone_photos, "_jpeg", lambda source, folder: Path(source).read_bytes())

    def viewed(self, n):
        return base64.b64decode(phone_photos.view({"id": uid(n)})["jpeg"])


class SearchTest(PhotosCase):
    def test_search_filters_newest_first_capped_at_20(self):
        self.mac([{"n": n, "when": (2026, 9, n, 12, 0)} for n in range(1, 26)])
        out = phone_photos.search({})
        self.assertEqual([p["id"] for p in out["photos"]], [uid(n) for n in range(25, 5, -1)])
        self.assertEqual(out["photos"][0]["date"], "2026-09-25 12:00")
        self.assertEqual(out["photos"][0]["place"], "")
        # the cap comes after filtering: the oldest five are still found
        self.assertEqual(self.ids(to="2026-09-05"), [uid(n) for n in (5, 4, 3, 2, 1)])

    def test_search_words_place_near_and_dates(self):
        self.mac([{"n": 1, "when": (2026, 3, 8, 0, 30), "lat": 32.7206835, "lon": -117.2307088},
                  {"n": 2, "when": (2026, 3, 8, 23, 30), "lat": 32.7220000, "lon": -117.2307088},  # 146 m north
                  {"n": 3, "when": (2026, 3, 9, 0, 30), "lat": 32.7230000, "lon": -117.2307088},  # 258 m north
                  {"n": 4, "when": (2026, 11, 1, 23, 30)},
                  {"n": 5, "when": (2026, 11, 2, 0, 30)},
                  {"n": 6, "when": (2026, 3, 7, 23, 30)}],
                 [(1500, "Lamp", [1, 2]), (1203, "LED", [1]), (1, "West Marine", [1]), (5, "San Diego", [1, 2]),
                  (2, "Cañon St", [2]), (1500, "100%_cotton", [3]), (1500, "100 cotton", [4]), (2300, "Apple iPhone", [5])])
        # both whole Pacific days, on the 23 hour day and the 25 hour day
        self.assertEqual(self.ids(**{"from": "2026-03-08", "to": "2026-03-08"}), [uid(2), uid(1)])
        self.assertEqual(self.ids(**{"from": "2026-11-01", "to": "2026-11-01"}), [uid(4)])
        self.assertEqual(self.ids(words="lAmP led"), [uid(1)])
        self.assertEqual(self.ids(words="marine lamp"), [uid(1)])
        self.assertEqual(self.ids(words="lamp sofa"), [])
        self.assertEqual(self.ids(words="%_"), [uid(3)])
        self.assertEqual(self.ids(words="iphone"), [])  # the camera model is not a label, text or place
        self.assertEqual(self.ids(words="canon"), [uid(2)])
        self.assertEqual(self.ids(place="west marine"), [uid(1)])
        self.assertEqual(self.ids(place="lamp"), [])
        self.assertEqual(self.ids(near="32.7206835,-117.2307088"), [uid(2), uid(1)])
        places = {p["id"]: p["place"] for p in phone_photos.search({})["photos"]}
        self.assertEqual(places[uid(1)], "West Marine")
        self.assertEqual(places[uid(2)], "Cañon St")
        self.assertEqual(places[uid(3)], "32.72300,-117.23071")
        self.assertEqual(places[uid(4)], "")

    def test_search_bad_input_and_missing_search_db(self):
        self.mac([{"n": 1, "when": (2026, 9, 1, 12, 0), "lat": 32.72, "lon": -117.23}])
        for params in ({"from": "09/01/2026"}, {"to": "2026-02-30"}, {"from": "20260901"}, {"from": ""},
                       {"near": "32.7"}, {"near": "north,west"}, {"near": "91,0"}, {"near": "nan,0"},
                       {"from": "2026-09-02", "to": "2026-09-01"}, {"words": "  "}, {"place": ""}):
            with self.assertRaises(phone_photos.PhotoError, msg=params) as caught:
                phone_photos.search(params)
            self.assertNotIn("\n", str(caught.exception))
        self.assertEqual(self.ids(**{"from": "2026-09-01", "near": "32.72,-117.23"}), [uid(1)])
        for params in ({"words": "lamp"}, {"place": "San Diego"}):
            with self.assertRaisesRegex(phone_photos.PhotoError, "Apple's labels are not there"):
                phone_photos.search(params)


class ViewTest(PhotosCase):
    def test_view_picks_local_file_then_photos_export(self):
        self.raw_jpeg()
        self.mac([{"n": n, "when": (2026, 9, n, 12, 0), "adjusted": int(n == 3)} for n in range(1, 6)])
        self.local(f"originals/A/{uid(1)}.jpeg", b"original")
        self.local(f"resources/derivatives/0/{uid(1)}_1_105_c.jpeg", b"derivative")
        self.local(f"resources/derivatives/masters/0/{uid(2)}_4_5005_c.jpeg", b"small")
        self.local(f"resources/derivatives/0/{uid(2)}_1_105_c.jpeg", b"bigger derivative")
        self.local(f"originals/A/{uid(3)}.jpeg", b"before the edit")
        self.local(f"resources/derivatives/0/{uid(3)}_1_105_c.jpeg", b"edited")
        self.local(f"resources/derivatives/masters/0/{uid(4)}_4_5005_c.jpeg", b"thumbnail only")
        self.assertEqual(self.viewed(1), b"original")
        self.assertEqual(self.viewed(2), b"bigger derivative")
        self.assertEqual(self.viewed(3), b"edited")
        self.assertEqual(self.viewed(4), b"thumbnail only")
        self.assertEqual(self.viewed(5), f"exported:{uid(5)}/L0/001".encode())

    def test_view_unknown_video_or_unfetchable(self):
        self.raw_jpeg()
        self.mac([{"n": 1, "when": (2026, 9, 1, 12, 0), "kind": 1}, {"n": 2, "when": (2026, 9, 2, 12, 0)}])
        self.local(f"originals/A/{uid(1)}.jpeg", b"movie")
        self.env(FAKE_EXPORT_FAILS="1")
        for n, words in ((9, "search again"), (1, "video"), (2, "only in iCloud")):
            with self.assertRaisesRegex(phone_photos.PhotoError, words):
                phone_photos.view({"id": uid(n)})
        with self.assertRaisesRegex(phone_photos.PhotoError, "id is required"):
            phone_photos.view({})

    @unittest.skipUnless(Path("/usr/bin/sips").exists() and shutil.which("uv"), "needs macOS sips, and uv for Pillow")
    def test_view_jpeg_is_upright_and_at_most_1280(self):
        """The real image step, through the CLI with sips and Pillow (uv downloads it when it is not cached)."""
        pillow = ["uv", "run", "--no-project", "-q", "--with", "pillow", "python"]
        self.mac([{"n": 1, "when": (2026, 9, 1, 12, 0)}])
        width, height = 3000, 1000
        pixels = b"\x40\x80\xc0" * width * height
        bmp = self.root / "wide.bmp"
        bmp.write_bytes(b"BM" + struct.pack("<IHHIIiiHHIIiiII", 54 + len(pixels), 0, 0, 54, 40, width, height, 1, 24,
                                            0, len(pixels), 2835, 2835, 0, 0) + pixels)
        subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", str(bmp), "--out", str(self.root / "wide.jpg")],
                       capture_output=True, check=True, timeout=60)
        jpeg = (self.root / "wide.jpg").read_bytes()
        exif = b"Exif\0\0II*\0" + struct.pack("<IHHHIHHI", 8, 1, 0x0112, 3, 1, 6, 0, 0)  # orientation 6: turn right
        self.local(f"originals/A/{uid(1)}.jpeg", jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + jpeg[2:])
        run = subprocess.run([*pillow, str(SKILL / "phone_photos.py"), "view", json.dumps({"id": uid(1)})],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        out = self.root / "out.jpg"
        out.write_bytes(base64.b64decode(json.loads(run.stdout)["jpeg"]))
        sizes = subprocess.run(["/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", str(out)], capture_output=True,
                               text=True, check=True, timeout=60).stdout.split()
        self.assertEqual(sizes[-4:], ["pixelWidth:", "427", "pixelHeight:", "1280"])


class SourceTest(PhotosCase):
    def test_hidden_trashed_and_videos_never_returned(self):
        self.raw_jpeg()
        assets = [{"n": 1, "when": (2026, 9, 1, 12, 0)}, {"n": 2, "when": (2026, 9, 2, 12, 0), "hidden": 1},
                  {"n": 3, "when": (2026, 9, 3, 12, 0), "trashed": 1},
                  {"n": 4, "when": (2026, 9, 4, 12, 0), "kind": 1}]  # a video
        groups = [(1500, "Lamp", [1, 2, 3, 4])]
        for source in ("mac", "phone"):
            with self.subTest(source):
                getattr(self, source)(assets, groups)
                (self.phone_dir / f"{uid(1)}.jpg").write_bytes(b"one")
                self.local(f"originals/A/{uid(1)}.jpeg", b"one")
                out = phone_photos.search({"words": "lamp"})
                self.assertEqual([p["id"] for p in out["photos"]], [uid(1)])
                self.assertEqual(out["newest"], "2026-09-01")
                self.assertEqual(self.ids(), [uid(1)])
                self.assertEqual(self.viewed(1), b"one")
                for n in (2, 3):
                    with self.assertRaisesRegex(phone_photos.PhotoError, "search again"):
                        phone_photos.view({"id": uid(n)})
                db = (self.library / "database" / "Photos.sqlite" if source == "mac"
                      else self.phone_dir / "Photos.sqlite")
                for column in ("ZHIDDEN", "ZTRASHEDSTATE"):  # hidden or deleted after the search returned it
                    with contextlib.closing(sqlite3.connect(db)) as connection, connection:
                        connection.execute(f"update ZASSET set {column}=1 where ZUUID=?", (uid(1),))
                    with self.assertRaisesRegex(phone_photos.PhotoError, "search again"):
                        phone_photos.view({"id": uid(1)})
                    with contextlib.closing(sqlite3.connect(db)) as connection, connection:
                        connection.execute(f"update ZASSET set {column}=0 where ZUUID=?", (uid(1),))

    def test_source_phone_then_mac_library(self):
        self.mac([{"n": 1, "when": (2026, 10, 1, 12, 0)}])
        self.phone([{"n": 2, "when": (2026, 12, 23, 12, 0)}])
        out = phone_photos.search({})
        self.assertEqual((out["source"], out["newest"], out["note"]), ("iPhone over USB", "2026-12-23", ""))
        self.assertEqual([p["id"] for p in out["photos"]], [uid(2)])
        with self.assertRaisesRegex(phone_photos.PhotoError, "only in iCloud"):
            phone_photos.view({"id": uid(2)})
        with self.assertRaisesRegex(phone_photos.PhotoError, "search again"):  # the Mac's id, phone plugged in
            phone_photos.view({"id": uid(1)})

        async def unpaired():
            return False
        for case in ("pull fails", "not paired", "photos.py missing"):
            with self.subTest(case), unittest.mock.patch.dict(os.environ), unittest.mock.patch.object(
                    phone_photos, "_phone_ready", unpaired if case == "not paired" else phone_photos._phone_ready):
                if case == "pull fails":
                    os.environ["FAKE_PHONE_FAILS"] = "1"
                if case == "photos.py missing":
                    os.environ["SCRUM_PHOTOS_PY"] = str(self.root / "no-photos.py")
                out = phone_photos.search({"from": "2026-11-01"})
                self.assertEqual((out["source"], out["newest"]), ("this Mac's Photos library", "2026-10-01"))
                self.assertEqual(out["photos"], [])
                self.assertIn("iPhone was not reached", out["note"])

    def test_photos_py_prints_stay_out_of_the_reply(self):
        self.raw_jpeg()
        self.phone([{"n": 2, "when": (2026, 12, 23, 12, 0)}])
        (self.phone_dir / f"{uid(2)}.jpg").write_bytes(b"two")
        for command, params in (("search", {}), ("view", {"id": uid(2)})):
            with self.subTest(command):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    phone_photos.main([command, json.dumps(params)])
                self.assertEqual(json.loads(out.getvalue())["source"], "iPhone over USB")  # one JSON object, no more
                self.assertIn("pulled\n", err.getvalue())

    def test_untrusted_iphone_is_not_asked_to_pair(self):
        async def create_using_usbmux(autopair=True):
            if autopair:
                raise AssertionError("this would raise the Trust dialog")
            return types.SimpleNamespace(paired=False)
        lockdown = types.ModuleType("pymobiledevice3.lockdown")
        lockdown.create_using_usbmux = create_using_usbmux
        modules = {"pymobiledevice3": types.ModuleType("pymobiledevice3"), "pymobiledevice3.lockdown": lockdown}
        with unittest.mock.patch.dict(sys.modules, modules):
            self.assertIs(asyncio.run(PHONE_READY()), False)

    @unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")
    def test_neither_source_is_one_sentence(self):
        def cli(command="search"):
            run = subprocess.run([sys.executable, str(SKILL / "phone_photos.py"), command, "{}"], capture_output=True,
                                 text=True, timeout=60)
            self.assertNotIn("Traceback", run.stdout + run.stderr)
            return json.loads(run.stdout)
        self.assertIn("iPhone nor this Mac's Photos library could be read", cli()["error"])  # no library at all
        database = self.library / "database" / "Photos.sqlite"
        database.parent.mkdir(parents=True)
        database.write_bytes(b"not a database" * 100)
        self.assertIn("iPhone nor this Mac's Photos library could be read", cli()["error"])
        database.unlink()
        self.mac([{"n": 1, "when": (2026, 9, 1, 12, 0)}])
        database.chmod(0)  # what a macOS permission refusal looks like to the reader
        self.addCleanup(database.chmod, 0o644)
        self.assertIn("Full Disk Access", cli()["error"])
        self.assertIn("error", cli("delete"))

    def test_read_only_and_temp_folder_removed(self):
        self.raw_jpeg()
        self.mac([{"n": 1, "when": (2026, 9, 1, 12, 0)}, {"n": 2, "when": (2026, 9, 2, 12, 0)}], [(1500, "Lamp", [1])])
        self.local(f"originals/A/{uid(1)}.jpeg", b"one")
        database = self.library / "database" / "Photos.sqlite"
        with contextlib.closing(sqlite3.connect(database)) as connection:
            connection.execute("pragma journal_mode=wal")  # closed, so no -wal or -shm file is left beside it
        beside = sorted(p.name for p in database.parent.iterdir())
        with contextlib.closing(phone_photos._open_ro(database)) as connection:
            self.assertEqual(connection.execute("select count(*) from ZASSET").fetchone(), (2,))
            self.assertEqual(sorted(p.name for p in database.parent.iterdir()), beside)
        with contextlib.closing(sqlite3.connect(database)) as writer:  # Photos is running: there is a -wal
            writer.execute("select count(*) from ZASSET")
            with contextlib.closing(phone_photos._open_ro(database)) as connection:
                with self.assertRaises(sqlite3.OperationalError):
                    connection.execute("delete from ZASSET")

        def snapshot():
            return {str(p.relative_to(self.root)): p.read_bytes()
                    for folder in (self.library, self.skill) for p in folder.rglob("*") if p.is_file()}
        temp = self.root / "temp"
        temp.mkdir()
        self.patch(tempfile, "tempdir", str(temp))
        self.patch(sys, "dont_write_bytecode", False)
        before = snapshot()
        phone_photos.search({"words": "lamp"})
        self.viewed(1)
        self.viewed(2)  # through the export
        self.env(FAKE_EXPORT_FAILS="1")
        with self.assertRaises(phone_photos.PhotoError):
            phone_photos.view({"id": uid(2)})
        self.assertEqual(list(temp.iterdir()), [])
        self.assertEqual(snapshot(), before)
        self.phone([{"n": 3, "when": (2026, 9, 3, 12, 0)}])
        (self.phone_dir / f"{uid(3)}.jpg").write_bytes(b"three")
        phone_before = {p.name: p.read_bytes() for p in self.phone_dir.iterdir()}
        before = snapshot()
        phone_photos.search({})
        self.viewed(3)
        self.assertEqual(list(temp.iterdir()), [])
        self.assertEqual(snapshot(), before)  # no __pycache__ beside photos.py either
        self.assertEqual({p.name: p.read_bytes() for p in self.phone_dir.iterdir()}, phone_before)


if __name__ == "__main__":
    unittest.main()
