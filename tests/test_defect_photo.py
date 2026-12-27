#!/usr/bin/env python3
"""defect_photo.py on a fixture chat database: it saves the photo Trevor texted to himself, or says nothing was saved."""
import concurrent.futures, fcntl, os, shutil, sqlite3, subprocess, sys, tempfile, threading, unittest, unittest.mock  # noqa: E401
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "trevskills-scrum"))
import defect_photo  # noqa: E402

ME = "+15555550100"
NOW = datetime(2026, 12, 22, 20, 30, tzinfo=timezone.utc).timestamp()  # 12:30 pm Pacific
APPLE_EPOCH = 978307200
JPEG = b"\xff\xd8\xff\xe0"


class DefectPhotoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.photos = self.tmp / "defect-photos"
        self.db = self.tmp / "chat.db"
        con = sqlite3.connect(self.db)
        con.executescript(
            "CREATE TABLE message (date INTEGER, associated_message_type INTEGER);"
            "CREATE TABLE chat (guid TEXT);"
            "CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);"
            "CREATE TABLE attachment (filename TEXT, mime_type TEXT, uti TEXT, transfer_name TEXT);"
            "CREATE TABLE message_attachment_join (message_id INTEGER, attachment_id INTEGER);")
        con.close()
        env = unittest.mock.patch.dict(os.environ, {"SCRUM_DEFECT_PHOTOS": str(self.photos),
                                                    "SCRUM_CHAT_DB": str(self.db), "SCRUM_NOTIFY_TO": ME})
        env.start()
        self.addCleanup(env.stop)
        clock = unittest.mock.patch.object(defect_photo.time, "time", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def source(self, name, data):
        path = self.tmp / name
        path.write_bytes(data)
        return path

    def text(self, files, minutes_ago=5, guid="iMessage;-;" + ME, reaction=0, mime="image/jpeg"):
        """One message carrying `files` (a path, or None for a photo this Mac has no file name for yet)."""
        con = sqlite3.connect(self.db)
        with con:
            date = int((NOW - minutes_ago * 60 - APPLE_EPOCH) * 1_000_000_000)
            message = con.execute("INSERT INTO message VALUES (?, ?)", (date, reaction)).lastrowid
            chat = con.execute("INSERT INTO chat VALUES (?)", (guid,)).lastrowid
            con.execute("INSERT INTO chat_message_join VALUES (?, ?)", (chat, message))
            for file in files:
                attachment = con.execute("INSERT INTO attachment VALUES (?, ?, NULL, NULL)",
                                         (None if file is None else str(file), mime)).lastrowid
                con.execute("INSERT INTO message_attachment_join VALUES (?, ?)", (message, attachment))
        con.close()

    def save(self, order=560, color="Heather Grey", size="M", defect="hole", garment="Tee", **more):
        return defect_photo.save_defect_photo(order, garment, color, size, defect, **more)

    def saved_files(self):
        return sorted(str(p.relative_to(self.photos)) for p in self.photos.rglob("*") if p.is_file() and p.name != ".lock")

    # criterion 1
    def test_saves_newest_self_photo_named_with_order(self):
        self.text([self.source("older.jpg", JPEG + b"older")], minutes_ago=30)
        self.text([self.source("newest.HEIC", b"newest photo")], minutes_ago=10, mime="image/heic")
        self.text([self.source("customer.jpg", JPEG + b"customer")], minutes_ago=1, guid="iMessage;-;+15555550999")
        self.text([self.source("group.jpg", JPEG + b"group")], minutes_ago=1, guid="iMessage;+;chat123")
        self.text([self.source("tapback.jpg", JPEG + b"tapback")], minutes_ago=1, reaction=2000)
        self.text([self.source("notes.pdf", b"%PDF")], minutes_ago=2, mime="application/pdf")
        paths = self.save()
        expected = self.photos / "order-560" / "order-560_tee_heather-grey_m_hole_2026-12-22-1220.HEIC"
        self.assertEqual(paths, [str(expected)])
        self.assertEqual(expected.read_bytes(), b"newest photo")

    def test_saves_every_image_of_the_newest_message(self):
        self.text([self.source("a.jpg", JPEG + b"front"), self.source("b.png", b"back")])
        paths = self.save()
        folder = self.photos / "order-560"
        self.assertEqual(paths, [str(folder / "order-560_tee_heather-grey_m_hole_2026-12-22-1225.jpg"),
                                 str(folder / "order-560_tee_heather-grey_m_hole_2026-12-22-1225-2.png")])
        self.assertEqual([Path(p).read_bytes() for p in paths], [JPEG + b"front", b"back"])

    def test_stamp_is_pacific_on_both_sides_of_daylight_saving(self):
        summer = datetime(2026, 7, 1, 20, 0, tzinfo=timezone.utc).timestamp()
        with unittest.mock.patch.object(defect_photo.time, "time", return_value=summer):
            self.text([self.source("july.jpg", JPEG + b"july")], minutes_ago=(NOW - summer) / 60)
            self.assertIn("_2026-07-01-1300.jpg", self.save()[0])

    # criterion 2
    def refused(self, *words, **more):
        with self.assertRaises(defect_photo.DefectPhotoError) as caught:
            self.save(**more)
        for word in ("Nothing was saved", *words):
            self.assertIn(word, str(caught.exception))

    def test_refuses_without_a_recent_self_photo(self):
        self.refused("text it to yourself")
        self.text([self.source("old.jpg", JPEG)], minutes_ago=61)
        self.text([self.source("other.jpg", JPEG)], guid="iMessage;-;+15555550999")
        self.refused("text it to yourself")
        with unittest.mock.patch.dict(os.environ, {"SCRUM_NOTIFY_TO": ""}), \
                unittest.mock.patch.object(Path, "home", return_value=self.tmp):
            self.refused("notify-to")
        self.assertEqual(self.saved_files(), [])

    def test_missing_or_failed_copy_saves_nothing(self):
        self.text([self.source("earlier.jpg", JPEG + b"previous shirt")], minutes_ago=20)
        self.text([self.source("here.jpg", JPEG + b"here"), self.tmp / "not-downloaded.jpg"])
        self.refused("not on the Mac yet")
        self.text([None], minutes_ago=4)
        self.refused("not on the Mac yet")
        self.text([self.source("empty.jpg", b"")], minutes_ago=3)
        self.refused("not on the Mac yet")
        self.assertEqual(self.saved_files(), [])

        self.text([self.source("a.jpg", JPEG + b"a"), self.source("b.jpg", JPEG + b"b")], minutes_ago=2)
        real_copy = shutil.copyfile
        copies = []

        def disk_fills(source, target):
            copies.append(source)
            if len(copies) == 2:
                Path(target).write_bytes(b"half")
                raise OSError(28, "No space left on device")
            return real_copy(source, target)

        with unittest.mock.patch.object(defect_photo.shutil, "copyfile", disk_fills):
            self.refused("No space left")
        self.assertEqual(self.saved_files(), [])

        with unittest.mock.patch.object(defect_photo.shutil, "copyfile",
                                        lambda source, target: Path(target).write_bytes(b"no")):
            self.refused("copy failed")
        self.assertEqual(self.saved_files(), [])

    def test_a_failed_save_is_undone_before_a_waiting_call_can_see_it(self):
        self.text([self.source("a.jpg", JPEG + b"a"), self.source("b.jpg", JPEG + b"b")])
        real_copy, real_unlink = shutil.copyfile, Path.unlink
        lock_held = []

        def second_copy_fails(source, target):
            if Path(source).name == "b.jpg":
                raise OSError(28, "No space left on device")
            return real_copy(source, target)

        def unlink(path, missing_ok=False):
            if path.name.startswith("order-"):  # a saved photo, not a temporary file
                with open(self.photos / ".lock") as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        lock_held.append(False)
                    except BlockingIOError:
                        lock_held.append(True)
            return real_unlink(path, missing_ok=missing_ok)

        with unittest.mock.patch.object(defect_photo.shutil, "copyfile", second_copy_fails), \
                unittest.mock.patch.object(Path, "unlink", unlink):
            self.refused("No space left")
        self.assertEqual(lock_held, [True])
        self.assertEqual(self.saved_files(), [])

    def test_a_photo_folder_that_cannot_be_made_saves_nothing(self):
        self.text([self.source("a.jpg", JPEG + b"a")])
        self.photos.write_bytes(b"a file is in the way")
        self.refused("copy failed")

    def test_unreadable_chat_db_says_full_disk_access(self):
        self.db.write_bytes(b"not a database, " * 100)
        self.refused("Full Disk Access")
        self.db.unlink()
        self.refused("Full Disk Access")
        self.assertFalse(self.db.exists())

    # criterion 3
    def test_retry_returns_the_same_file(self):
        photos = [self.source("a.jpg", JPEG + b"front"), self.source("b.jpg", JPEG + b"back")]
        self.text(photos, minutes_ago=20)
        first = self.save()
        self.assertEqual(self.save(), first)
        self.text(photos, minutes_ago=2)  # the same photos texted again
        self.assertEqual(self.save(color="heather grey"), first)
        self.assertEqual(self.saved_files(), ["order-560/order-560_tee_heather-grey_m_hole_2026-12-22-1210-2.jpg",
                                              "order-560/order-560_tee_heather-grey_m_hole_2026-12-22-1210.jpg"])

    def test_same_photo_under_other_labels_is_refused(self):
        self.text([self.source("previous.jpg", JPEG + b"previous shirt")])
        self.save()
        name = "order-560_tee_heather-grey_m_hole_2026-12-22-1225.jpg"
        self.refused(name, size="L")
        self.refused(name, color="black")
        self.refused(name, defect="stain")
        self.refused(name, order=561)
        self.assertEqual(self.saved_files(), ["order-560/" + name])

    def test_fine_photos_are_kept_apart_from_the_vendors(self):
        self.text([self.source("bad.jpg", JPEG + b"bad shirt")], minutes_ago=10)
        [bad] = self.save()
        self.refused(bad, fine=True, defect=None)  # the vendor's photo is never taken as the next, fine shirt's
        self.text([self.source("ok.jpg", JPEG + b"fine shirt")])
        fine = self.photos / "order-560" / "fine" / "order-560_tee_heather-grey_m_fine_2026-12-22-1225.jpg"
        self.assertEqual(self.save(fine=True, defect=None), [str(fine)])
        self.assertEqual(self.save(fine=True, defect=None), [str(fine)])
        self.refused(str(fine))  # nor a fine one as a bad shirt's
        self.refused("fine must be true or false", fine="no")
        self.assertEqual(self.saved_files(), sorted(str(Path(p).relative_to(self.photos)) for p in (bad, fine)))

    def test_same_defect_words_never_cross_between_fine_and_vendor(self):
        self.text([self.source("bad.jpg", JPEG + b"bad shirt")], minutes_ago=10)
        [bad] = self.save()
        with self.subTest("the vendor's photo is not returned as a fine one"):
            self.refused(bad, fine=True)
        self.text([self.source("ok.jpg", JPEG + b"fine shirt")])
        [fine] = self.save(fine=True)
        with self.subTest("a fine photo is not returned as the vendor's"):
            self.refused(fine)
        self.assertEqual(self.saved_files(), ["order-560/fine/order-560_tee_heather-grey_m_hole_2026-12-22-1225.jpg",
                                              "order-560/order-560_tee_heather-grey_m_hole_2026-12-22-1220.jpg"])

    def test_never_overwrites(self):
        folder = self.photos / "order-560"
        base = "order-560_tee_heather-grey_m_hole_2026-12-22-1225"
        folder.mkdir(parents=True)
        (folder / f"{base}.png").write_bytes(b"kept")
        self.text([self.source("a.jpg", JPEG + b"second shirt")])
        self.assertEqual(self.save(), [str(folder / f"{base}-2.jpg")])
        self.assertEqual((folder / f"{base}.png").read_bytes(), b"kept")

        self.text([self.source("b.jpg", JPEG + b"third shirt")], minutes_ago=4)
        real_copy = shutil.copyfile
        taken = folder / "order-560_tee_heather-grey_m_hole_2026-12-22-1226.jpg"

        def another_writer_takes_the_name(source, target):
            taken.write_bytes(b"theirs")
            return real_copy(source, target)

        with unittest.mock.patch.object(defect_photo.shutil, "copyfile", another_writer_takes_the_name):
            self.refused("copy failed")
        self.assertEqual(taken.read_bytes(), b"theirs")

    def test_two_calls_at_once_write_one_file(self):
        self.text([self.source("a.jpg", JPEG + b"one shirt")])
        real_copy = shutil.copyfile
        together = threading.Barrier(2)

        def copy_beside_the_other_call(source, target):
            try:
                together.wait(timeout=1)  # only one call gets here when they take turns
            except threading.BrokenBarrierError:
                pass
            return real_copy(source, target)

        with unittest.mock.patch.object(defect_photo.shutil, "copyfile", copy_beside_the_other_call), \
                concurrent.futures.ThreadPoolExecutor(2) as pool:
            first, second = [call.result(timeout=60) for call in [pool.submit(self.save), pool.submit(self.save)]]
        self.assertEqual(first, second)
        self.assertEqual(self.saved_files(), ["order-560/order-560_tee_heather-grey_m_hole_2026-12-22-1225.jpg"])

    # criterion 4
    def test_rejects_bad_order_and_labels(self):
        self.text([self.source("a.jpg", JPEG + b"shirt")])
        for order in (0, -1, 1.5, True, None, "560"):
            self.refused("order must be a whole number", order=order)
        for name in ("garment", "color", "size", "defect"):
            for label in ("", "   ", "!/..", None):
                self.refused(f"{name} is required", **{name: label})
        self.assertEqual(self.saved_files(), [])
        paths = self.save(order=1, color="../../Tie_Dye  Blue", size="2XL/", defect="..\\Hole: 1\u201d")
        self.assertEqual(paths, [str(self.photos / "order-1" / "order-1_tee_tie-dye-blue_2xl_hole-1_2026-12-22-1225.jpg")])

    # criterion 5
    def cli(self, file, size="M"):
        script = Path(defect_photo.__file__)
        return subprocess.run([sys.executable, str(script), "--order", "560", "--garment", "tee", "--color", "heather grey", "--size", size,
                               "--defect", "hole", "--file", str(file)], capture_output=True, text=True, timeout=60)

    def test_cli_saves_a_given_file(self):
        photo = self.source("found.png", b"\x89PNG\r\n\x1a\nthe tee")
        os.utime(photo, (NOW - 600, NOW - 600))
        saved = self.photos / "order-560" / "order-560_tee_heather-grey_m_hole_2026-12-22-1220.png"
        run = self.cli(photo)
        self.assertEqual((run.returncode, run.stdout), (0, f"{saved}\n"), run.stderr)
        self.assertEqual(saved.read_bytes(), b"\x89PNG\r\n\x1a\nthe tee")

        other_labels = self.cli(photo, size="L")
        self.assertNotEqual(other_labels.returncode, 0)
        self.assertIn(saved.name, other_labels.stderr)

        for bad in (self.tmp / "missing.jpg", self.source("notes.txt", JPEG), self.source("renamed.jpg", b"just text"),
                    self.source("blank.jpg", b""), self.tmp):
            run = self.cli(bad)
            self.assertNotEqual(run.returncode, 0, bad)
            self.assertIn("Nothing was saved", run.stderr, bad)
        self.assertEqual(self.saved_files(), ["order-560/" + saved.name])

        run = subprocess.run([sys.executable, str(Path(defect_photo.__file__)), "--order", "560", "--garment", "tee", "--color", "grey",
                              "--size", "M", "--defect", "hole"], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn("text it to yourself", run.stderr)

    def test_given_heic_and_webp_files_are_images(self):
        for order, name, data in ((1, "a.HEIC", b"\x00\x00\x00\x18ftypheic more"), (2, "b.webp", b"RIFF\x04\x00\x00\x00WEBPVP8 ")):
            self.assertEqual(len(self.save(order=order, file=str(self.source(name, data)))), 1)

    def test_a_handle_with_a_wildcard_matches_only_its_own_thread(self):
        self.text([self.source("mine.jpg", JPEG + b"mine")], minutes_ago=5, guid="iMessage;-;a_b%c@example.com", mime=None)
        self.text([self.source("theirs.jpg", JPEG + b"theirs")], minutes_ago=1, guid="iMessage;-;axbyc@example.com")
        with unittest.mock.patch.dict(os.environ, {"SCRUM_NOTIFY_TO": "a_b%c@example.com"}):
            [path] = self.save()
        self.assertEqual(Path(path).read_bytes(), JPEG + b"mine")


if __name__ == "__main__":
    unittest.main()
