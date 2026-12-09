import copy
import io
from pathlib import Path
from time import perf_counter
import unittest

import numpy as np
from PIL import Image, ImageDraw

from backend.core import command, executable
from backend.film import render_film, validate_film
from backend.media import probe
from backend.overlays import ASSET_FOLDER, import_image, overlay_font, raster_overlay
from tests import test_incremental_preview


def text_overlay(name="text", **overrides):
    return {"id": name, "type": "text", "layer": 0, "visible": True, "start_ms": 250, "end_ms": 2250,
            "x": .1, "y": .1, "width": .7, "height": .55, "text": "挪威旅行・第一天\nNorway 2026", "font_family": "cjk",
            "font_size": 105, "bold": True, "italic": True, "align": "left", "text_color": "#ffffff",
            "text_opacity": 1, "background_enabled": True, "background_color": "#ff0000",
            "background_opacity": .65, "padding": 40, "radius": 30, **overrides}


class OverlayTests(unittest.TestCase):
    setUp = test_incremental_preview.IncrementalPreviewTests.setUp

    def fixture(self):
        fixture = test_incremental_preview.IncrementalPreviewTests()
        fixture.store, fixture.source = self.store, self.source
        fixture.fixture()
        self.studio, self.project, self.edit = fixture.studio, fixture.project, fixture.edit
        self.assets = self.store.data / ASSET_FOLDER
        sources = [Path(clip["path"]) for clip in self.edit["clips"]]
        self.originals = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in sources}

    def image(self, format="PNG"):
        image = Image.new("RGBA" if format != "JPEG" else "RGB", (120, 120))
        ImageDraw.Draw(image).rectangle((30, 30, 90, 90), fill="#00ff00")
        with io.BytesIO() as output:
            image.save(output, format=format, lossless=True)
            return import_image(self.assets, output.getvalue())

    def test_raster_text_style_transparency_and_formats(self):
        self.fixture()
        overlay = text_overlay()
        font, _, _ = overlay_font(overlay)
        self.assertTrue(font.is_file())
        raster = np.asarray(raster_overlay(overlay, 16 / 9, self.assets))
        self.assertTrue((raster[:, :, 3] == 166).any())
        self.assertTrue((raster[:, :, 3] == 255).any())
        self.assertEqual(tuple(raster[0, 0]), (0, 0, 0, 0))
        without_box = raster_overlay({**overlay, "background_enabled": False}, 16 / 9, self.assets)
        self.assertGreater(raster_overlay(overlay, 16 / 9, self.assets).getchannel("A").histogram()[166],
                           without_box.getchannel("A").histogram()[166])
        for fmt in ("PNG", "JPEG", "WEBP"):
            with self.subTest(format=fmt):
                asset = self.image(fmt)
                layer = {"type": "image", "asset": asset, "rotation": 90, "opacity": .5, "width": .3, "height": .25}
                rendered = raster_overlay(layer, 16 / 9, self.assets)
                self.assertEqual(rendered.getpixel((rendered.width // 2, rendered.height // 2))[3], 128)
                self.assertEqual(rendered.getpixel((0, 0))[3], 0)
        with self.assertRaises(ValueError):
            import_image(self.assets, b"not an image")
        with self.assertRaises(ValueError):
            raster_overlay({"type": "image", "asset": "../escape.png", "rotation": 0, "opacity": 1,
                            "width": .3, "height": .3}, 16 / 9, self.assets)

    def test_aligned_text_rasterizes_fractional_font_bounds(self):
        for text in ("Start FastLIVO Node SLAM Mode", "Start FastLIVO\nNode SLAM Mode"):
            for background_enabled in (True, False):
                origins = []
                for align in ("left", "center", "right"):
                    with self.subTest(text=text, align=align, background=background_enabled):
                        overlay = text_overlay(text=text, font_family="sans", font_size=60, bold=False, italic=False,
                                               align=align, background_enabled=background_enabled)
                        raster = raster_overlay(overlay, 16 / 9, None)
                        box = raster.getbbox()
                        self.assertIsNotNone(box)
                        origins.append(box[0])
                self.assertEqual(origins, sorted(set(origins)))

    def test_preview_export_cache_portability_and_retime(self):
        self.fixture()
        asset = self.image()
        image = {"id": "logo", "type": "image", "asset": asset, "name": "Logo", "rotation": 0, "opacity": 1,
                 "x": .1, "y": .1, "width": .35, "height": .35, "start_ms": 500, "end_ms": 1500, "layer": 3, "visible": True}
        self.edit["overlays"] = [text_overlay(), text_overlay("right", layer=1, text="English", font_family="sans",
                                  align="center", x=.55, y=.64, width=.4, height=.3), text_overlay("hidden", visible=False, layer=4), image]
        elapsed = {}
        def preview(label, low=False):
            self.studio.save(self.project, self.edit)
            start = perf_counter()
            result = self.studio.task(self.project, "preview", {"low_quality": low}, lambda *_: None)
            elapsed[label] = round(perf_counter()-start, 3)
            assert result["preview"]
            path = self.store.cache / "previews" / (result["preview"].split("/")[-1] + ".mp4")
            return path, result["preview_cache"]

        normal, stats = preview("cold overlapping")
        self.assertEqual(stats["rendered_shots"], 3)
        self.assertTrue(preview("warm overlapping")[1]["full_cache_hit"])
        self.edit["overlays"][0]["text_color"] = "#00ffee"
        edited, stats = preview("text-only changes")
        self.assertNotEqual(edited, normal)
        self.assertEqual((stats["reused_shots"], stats["rendered_shots"]), (3, 0))
        image["x"] = .18
        moved, stats = preview("image-position changes")
        self.assertNotEqual(moved, edited)
        self.assertEqual((stats["reused_shots"], stats["rendered_shots"]), (3, 0))
        low, _ = preview("low overlapping", low=True)
        export = render_film(self.edit, self.store.output / "final.mp4", self.store.cache, asset_root=self.assets)

        def frame_pixels(path):
            track = next(item for item in probe(path)["streams"] if item["codec_type"] == "video")
            width, height = track["width"], track["height"]
            self.assertEqual(int(track["nb_frames"]), 72)
            # A normalized pixel inside the green logo, black elsewhere at start.
            x, y = round(width * .355 / 2) * 2, round(height * .275 / 2) * 2
            data = command([executable("ffmpeg"), "-v", "error", "-i", str(path), "-vf", f"crop=2:2:{x}:{y}",
                            "-an", "-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
            return np.frombuffer(data, np.uint8).reshape(-1, 4, 3).mean(axis=1)

        for output, size in ((moved, (640, 360)), (low, (160, 90)), (export, (1920, 1080))):
            track = next(stream for stream in probe(output)["streams"] if stream["codec_type"] == "video")
            self.assertEqual((track["width"], track["height"]), size)
            values = frame_pixels(output)
            self.assertLess(values[11, 1], 160)
            self.assertGreater(values[12, 1], 170, (output, values[10:16].tolist()))
            self.assertGreater(values[18, 1], 170)  # The visual clip changes here.
            self.assertGreater(values[35, 1], 170)
            self.assertLess(values[36, 1], 160)

        saved = self.store.output / "portable.travel.json"
        self.studio.save(self.project, self.edit, saved)
        self.assertTrue((saved.parent / ASSET_FOLDER / asset).is_file())
        duplicate = self.store.duplicate(self.project)
        self.assertEqual(self.studio.load(duplicate["id"], "travel")["overlays"], self.edit["overlays"])
        # Use a second asset store to simulate moving to another workspace.
        from backend.core import Store
        from backend.studio import Studio
        dest = self.store.data / "second"
        other = Studio(Store(dest/"data", dest/"cache", dest/"output", self.source))
        _, imported = other.import_edit(saved)
        self.assertEqual(imported["overlays"], self.edit["overlays"])
        self.assertTrue((other.store.data / ASSET_FOLDER / asset).is_file())
        old = copy.deepcopy(self.edit)
        song = {**self.edit["music"], "end_ms": 2000}
        changed = self.studio.task(self.project, "change-audio", {"music": song}, lambda *_: None)["edit"]
        self.assertEqual(changed["overlays"][0]["end_ms"], 1125)
        self.studio.save(self.project, old, sync_soundtrack=True)
        self.assertEqual(self.studio.load(self.project, "travel")["overlays"], old["overlays"])
        invalid = copy.deepcopy(old)
        invalid["overlays"][0]["end_ms"] = old["duration_ms"] + 1
        with self.assertRaisesRegex(ValueError, "end_ms"):
            validate_film(invalid)
        self.assertTrue(all((path.read_bytes(), path.stat().st_mtime_ns) == data for path, data in self.originals.items()))
        print("V12 fixture seconds", elapsed)

