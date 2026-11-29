import unittest

from PIL import Image

from backend.core import command, executable
from backend.media import probe, scan
from backend.previews import indexed_source, source_preview
from tests import test_media
from run import music_picker_options


class PreviewTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp

    def test_native_music_picker_prefers_music_then_media_then_app(self):
        root = self.source.parent
        music = self.source / "Music"
        self.assertEqual(music_picker_options(root / "missing", root)["directory"], str(root))
        self.assertEqual(music_picker_options(self.source, root)["directory"], str(self.source))
        music.mkdir()
        options = music_picker_options(self.source, root)
        self.assertEqual(options["directory"], str(music))
        self.assertIn("*.flac", options["file_types"][0])
        self.assertEqual(list(music.iterdir()), [])

    def test_larger_photo_cache_and_scope(self):
        visible = self.source / "visible"
        visible.mkdir()
        photo = visible / "portrait.JPG"
        Image.new("RGB", (1800, 2400), "orange").save(photo)
        before = photo.read_bytes(), photo.stat().st_mtime_ns
        project = self.store.project(folders=[visible])["id"]
        other = self.store.project(folders=[])["id"]
        scan(self.store, project)
        with self.store.db() as db:
            media = db.execute("SELECT id FROM media").fetchone()[0]
        row = indexed_source(self.store, project, media)
        self.assertIsNone(indexed_source(self.store, other, media))
        path, mime = source_preview(self.store, row)
        self.assertEqual(mime, "image/jpeg")
        self.assertTrue(path.is_relative_to(self.store.cache))
        with Image.open(path) as image:
            self.assertEqual(image.size, (900, 1200))
        stamp = path.stat().st_mtime_ns
        self.assertEqual(source_preview(self.store, row)[0].stat().st_mtime_ns, stamp)
        self.assertEqual(before, (photo.read_bytes(), photo.stat().st_mtime_ns))

    def test_unsupported_container_gets_cached_h264_proxy(self):
        video = self.source / "source.MOV"
        command([executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=20",
                 "-t", "1", "-c:v", "libx264", "-threads", "1", str(video)])
        before = video.read_bytes()
        project = self.store.project(folders=[self.source])["id"]
        scan(self.store, project)
        with self.store.db() as db:
            media = db.execute("SELECT id FROM media").fetchone()[0]
        item = indexed_source(self.store, project, media)
        proxy, mime = source_preview(self.store, item)
        self.assertEqual(mime, "video/mp4")
        self.assertTrue(proxy.is_relative_to(self.store.cache))
        self.assertEqual(probe(proxy)["streams"][0]["codec_name"], "h264")
        self.assertEqual(source_preview(self.store, item)[0], proxy)
        low, _ = source_preview(self.store, item, low=True)
        self.assertNotEqual(low, proxy)
        metadata = probe(low)
        track = metadata["streams"][0]
        self.assertEqual((track["width"], track["height"]), (160, 90))
        self.assertAlmostEqual(float(metadata["format"]["duration"]), 1, delta=.07)
        self.assertEqual(source_preview(self.store, item, low=True)[0], low)
        self.assertEqual(video.read_bytes(), before)
