import tempfile
import unittest
from pathlib import Path

from PIL import Image

from backend.core import Store
from backend.media import correction, media_rows, scan, timestamp


class MediaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.source = base / "source"
        self.source.mkdir()
        self.store = Store(base / "data", base / "cache", base / "output", self.source)

    def image(self, path, time=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        exif = Image.Exif()
        if time:
            exif[36867], exif[36881] = time, "+08:00"
        Image.new("RGB", (64, 48), "seagreen").save(path, "JPEG", exif=exif)
        return path

    def test_scope_cache_and_correction(self):
        first = self.image(self.source / "A" / "A.JPG", "2025:11:20 10:10:10")
        unknown = self.image(self.source / "A" / "child" / "B.PNG")
        self.image(self.source / "B" / "C.JPEG")
        (first.parent / "notes.txt").write_text("ignore")
        original = first.read_bytes(), first.stat().st_mtime_ns
        project = self.store.project(name="Trip", folders=[first.parent, unknown.parent])["id"]
        self.assertEqual(scan(self.store, project)["new"], 2)
        self.assertEqual(scan(self.store, project)["reused"], 2)
        rows = media_rows(self.store, project)
        self.assertEqual(rows[0]["capture"]["utc"], "2025-11-20T02:10:10+00:00")
        self.assertIsNone(rows[1]["capture"])
        other = self.store.project(name="Other", folders=[first.parent])["id"]
        self.assertEqual(scan(self.store, other)["reused"], 2)
        correction(self.store, project, rows[1]["id"], "2025-11-19T12:00")
        self.assertEqual(media_rows(self.store, other)[0]["capture"]["source"], "manual")
        self.assertEqual(original, (first.read_bytes(), first.stat().st_mtime_ns))
        self.image(unknown, "2025:11:23 12:00:00")
        self.assertEqual(scan(self.store, project)["changed"], 1)
        unknown.unlink()
        scan(self.store, project)
        self.assertTrue(media_rows(self.store, project)[0]["missing"])
        with self.assertRaises(ValueError):
            self.store.protect(first.parent / "export.mp4")

    def test_missing_and_empty_folder(self):
        empty = self.source / "empty"
        empty.mkdir()
        missing = self.source / "missing"
        project = self.store.project(folders=[empty, missing])["id"]
        result = scan(self.store, project)
        self.assertEqual(result["new"], 0)
        self.assertEqual(len(result["unavailable_folders"]), 1)
        self.assertEqual(media_rows(self.store, project), [])

    def test_instagram_publication_is_not_capture(self):
        photo = self.image(self.source / "IG_123.JPG")
        (self.source / "posts_1.json").write_text(
            '{"media":[{"uri":"media/IG_123.JPG","creation_timestamp":1763222400}]}')
        project = self.store.project(name="Trip", folders=[self.source, self.source / "missing"])["id"]
        scan(self.store, project)
        row = media_rows(self.store, project)[0]
        self.assertIsNone(row["capture"])
        self.assertEqual(row["timestamps"]["published"]["source"], "instagram_publication")
        self.assertTrue(photo.is_file())
        self.assertIsNone(timestamp("2025-11-19T12:00", "test", "low")["utc"])


if __name__ == "__main__":
    unittest.main()
