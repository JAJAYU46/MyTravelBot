import io
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from pypdf import PdfReader
from pptx import Presentation

from backend.book import export_book, generate_book
from backend.core import command, executable
from backend.film import audio_info, make_clip
from backend.media import media_rows, scan
from backend.sampling import analyze_library, open_frame, thumbnail
from backend.studio import Studio, references
from tests import test_media
from tests.test_film import music_file


class BookV7Tests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp

    def fixture(self):
        self.studio = Studio(self.store)
        self.project = self.store.project(folders=[self.source])
        self.settings = {"title": "V7 book", "pages": 4, "density": 1, "size": "A5", "orientation": "landscape",
                         "theme": "Alpine", "grouping": "date", "captions": True, "default_photo_fitting": "fit"}
        self.photo = self.source / "IMG_20260501_120000.JPG"
        image = Image.new("RGB", (160, 90), "red")
        ImageDraw.Draw(image).rectangle((80, 0, 159, 89), fill="blue")
        exif = Image.Exif()
        exif[274] = 3
        image.save(self.photo, exif=exif)
        self.video = self.source / "IMG_20260502_120000.MOV"
        self.unrelated = self.source / "IMG_20260503_120000.MOV"
        ffmpeg = executable("ffmpeg")
        command([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=red:s=160x90:r=24:d=2",
                 "-f", "lavfi", "-i", "color=lime:s=160x90:r=24:d=2", "-filter_complex",
                 "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", str(self.video)])
        self.unrelated.write_bytes(self.video.read_bytes())
        scan(self.store, self.project["id"])
        self.rows = media_rows(self.store, self.project["id"])
        self.before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.source.iterdir()}

    def film(self):
        row = next(row for row in self.rows if Path(row["path"]) == self.video)
        first = make_clip(row, 1000)
        first.update(source_in_ms=250, source_out_ms=1250)
        second = make_clip(row, 1000)
        second.update(source_in_ms=2300, source_out_ms=3300)
        still = make_clip(next(row for row in self.rows if row["kind"] == "image"), 1000)
        track = music_file(self.store.data / "track.wav")
        return self.studio.save(self.project["id"], {"schema_version": 1, "kind": "travel", "style": "Dynamic",
             "music": {**audio_info(track), "start_ms": 0, "end_ms": 3000}, "clips": [first, second, still],
             "snap": True, "seed": 0, "audio_analysis": {"beats": [], "energy": [], "tempo": None},
             "render": {"width": 1920, "height": 1080, "fps": 24}})

    def generate(self, **settings):
        return self.studio.task(self.project["id"], "book",
                                {"settings": {**self.settings, **settings}}, lambda *_: None)["edit"]

    def test_lock_uses_edited_ranges_and_expands_without_unrelated_video(self):
        self.fixture()
        with self.assertRaisesRegex(ValueError, "No Film Timeline"):
            self.generate(lock_video_media=True)
        film = self.film()
        book = self.generate(lock_video_media=True, pages=3)
        required = [photo for photo in references(book) if "film_clip_id" in photo]
        self.assertEqual([photo["film_clip_id"] for photo in required], [clip["id"] for clip in film["clips"][:2]])
        self.assertGreaterEqual(len(book["pages"]), 4)
        self.assertEqual({Path(photo["path"]) for photo in required}, {self.video})
        for index, (clip, still) in enumerate(zip(film["clips"], required)):
            self.assertGreaterEqual(still["frame_ms"], clip["source_in_ms"])
            self.assertLess(still["frame_ms"], clip["source_out_ms"])
            self.assertEqual(still["fit"], "fit")
            image = open_frame(still["path"], "video", still["frame_ms"])
            sample = image.getpixel((20, 20))
            self.assertEqual(max(range(3), key=lambda channel: sample[channel]), index)
        self.assertEqual(self.studio.load(self.project["id"], "book"), book)

        book = self.generate(lock_video_media=True, pages=6, default_photo_fitting="crop")
        self.assertTrue(any(photo["kind"] == "image" for photo in references(book)))
        self.assertTrue(all(photo["fit"] == "crop" for photo in references(book)))
        frozen = [photo for photo in references(book) if "film_clip_id" in photo]
        presentations = self.store.output / "book.pptx"
        pdf_path = self.store.output / "book.pdf"
        frozen[1]["rotation_degrees"] = 90
        self.studio.save(self.project["id"], book)
        export_book(book, "pptx", presentations)
        export_book(book, "pdf", pdf_path)
        pptx = Presentation(presentations)
        pdf = PdfReader(pdf_path)
        self.assertEqual(len(pdf.pages), len(book["pages"]))
        self.assertEqual((round(pptx.slide_width / 36000), round(pptx.slide_height / 36000)), (210, 148))
        pixels = []
        for slide in pptx.slides:
            for shape in slide.shapes:
                if shape.shape_type == 13:
                    picture = Image.open(io.BytesIO(shape.image.blob))
                    pixels.append((picture.size, picture.getpixel((20, 20))))
        self.assertTrue(any(w < h and g > r + 40 for (w, h), (r, g, b) in pixels))
        self.assertAlmostEqual(float(pdf.pages[0].mediabox.height) * 25.4 / 72, 148, places=2)
        self.assertEqual(self.before, {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.source.iterdir()})
        for name in ("film_clip_id", "source_in_ms", "source_out_ms"):
            frozen[0].pop(name)
        saved = self.studio.save(self.project["id"], book)
        self.assertEqual(len([photo for photo in references(saved) if "film_clip_id" in photo]), 1)
        relocated = self.source.parent / "relocated-fixture"
        self.source.rename(relocated)
        self.studio.relink(self.project["id"], self.source, relocated)
        reopened = self.studio.load(self.project["id"], "book")
        retained = next(photo for photo in references(reopened) if "film_clip_id" in photo)
        self.assertEqual(retained["frame_ms"], frozen[1]["frame_ms"])
        self.assertEqual(Path(retained["path"]).parent, relocated)
        self.assertEqual(open_frame(retained["path"], "video", retained["frame_ms"]).getpixel((20, 20))[1] > 150, True)

    def test_legacy_fitting_and_per_placement_exif_rotation(self):
        self.fixture()
        items, _ = analyze_library(self.store, [row for row in self.rows if row["kind"] == "image"])
        legacy = generate_book(self.project, items, {key: value for key, value in self.settings.items()
                                                    if key != "default_photo_fitting"})
        self.assertEqual({photo["fit"] for photo in references(legacy)}, {"crop"})
        book = generate_book(self.project, items, self.settings)
        base = thumbnail(self.store, items[0])
        with patch("backend.sampling.open_frame", side_effect=AssertionError("rotation should reuse the frame")):
            rotated = thumbnail(self.store, items[0], rotation=90)
        with Image.open(base) as image, Image.open(rotated) as portrait:
            self.assertGreater(image.width, image.height)
            self.assertGreater(portrait.height, portrait.width)
        first, second = references(book)
        first["rotation_degrees"] = 90
        second["rotation_degrees"] = 0
        output = self.store.output / "orient.pptx"
        export_book(book, "pptx", output)
        deck = Presentation(output)
        first, second = [Image.open(io.BytesIO(shape.image.blob)) for slide in deck.slides
                         for shape in slide.shapes if shape.shape_type == 13]
        self.assertLess(first.width, first.height)
        self.assertGreater(second.width, second.height)
        self.assertGreater(second.getpixel((20, 20))[2], second.getpixel((20, 20))[0])
