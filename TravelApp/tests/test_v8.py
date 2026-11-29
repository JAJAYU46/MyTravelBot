import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from backend import api, film
from backend.colors import video_color
from backend.core import command, executable
from backend.media import correction, media_rows, probe, scan
from backend.sampling import open_frame
from backend.studio import references
from tests import test_incremental_preview, test_v7_book


class TravelV8Tests(unittest.TestCase):
    setUp = test_v7_book.BookV7Tests.setUp

    def test_date_range_filters_before_analysis_and_keeps_mandatory_stills(self):
        fixture = test_v7_book.BookV7Tests()
        fixture.store, fixture.source = self.store, self.source
        fixture.fixture()
        legacy = fixture.film()
        project = fixture.project["id"]
        studio = fixture.studio
        report = lambda *_: None
        photo_path = self.source / "corrected.jpg"
        unknown_path = self.source / "unknown.jpg"
        outside_path = self.source / "IMG_20260429_120000.JPG"
        for path, color in zip((photo_path, unknown_path, outside_path), ("orange", "teal", "navy")):
            Image.new("RGB", (320, 180), color).save(path)
        scan(self.store, project)
        corrected = next(row for row in media_rows(self.store, project) if Path(row["path"]) == photo_path)
        correction(self.store, project, corrected["id"], "2026-04-30T00:01:00+08:00")
        state = {"enabled": True, "start": "2026-04-30", "end": "2026-05-01"}
        for invalid in ({"start": "2026-06-01"}, {"end": ""}, {"end": "2026-04-31"}, {"start": "20260430"}):
            with self.assertRaisesRegex(ValueError, "From and To"):
                self.store.project(project, settings={"sampling_date_range": {**state, **invalid}})
        self.store.project(project, settings={"sampling_date_range": state})
        self.assertEqual(studio.load(project, "travel"), legacy)
        self.assertEqual(len(media_rows(self.store, project)), 6)

        locked = legacy["clips"][0]
        locked["locked"] = True
        studio.save(project, legacy)
        expected = {str(photo_path), str(fixture.photo)}
        outside = next(row for row in media_rows(self.store, project) if Path(row["path"]) == outside_path)
        self.store.project(project, settings={"preferences": {"pinned": [outside["id"]], "excluded": []}})
        options = {"music": legacy["music"], "style": "Dynamic", "shot_plan": {"mode": "auto"}}
        with patch.object(studio, "analyzed", wraps=studio.analyzed) as analyzed:
            for mode, resample, plan in (("fast", False, {"mode": "auto"}),
                                         ("smart", True, {"mode": "exact", "target": 3}),
                                         ("fast", True, {"mode": "approximate", "target": 20})):
                generated = studio.task(project, "film", {**options, "mode": mode, "resample": resample,
                                                          "shot_plan": plan}, report)
                self.assertEqual({row["path"] for row in analyzed.call_args.args[3]}, expected)
                self.assertTrue(any("unknown capture dates" in warning for warning in generated["warnings"]))
                shot = next(clip for clip in generated["edit"]["clips"] if clip["id"] == locked["id"])
                self.assertEqual({key: value for key, value in shot.items() if key != "timeline_ms"},
                                 {key: value for key, value in locked.items() if key != "timeline_ms"})
                self.assertTrue(all(clip["path"] in expected for clip in generated["edit"]["clips"] if clip != shot))
            studio.task(project, "analyze", {}, report)
            self.assertEqual(len(analyzed.call_args.args[3]), 6)

        result = studio.task(project, "book", {"settings": {**fixture.settings, "lock_video_media": True}}, report)
        self.assertTrue(any("mandatory film still(s) outside" in warning for warning in result["warnings"]))
        placements = references(result["edit"])
        self.assertEqual({photo.get("film_clip_id") for photo in placements if photo["kind"] == "video"}, {locked["id"]})
        self.assertTrue(any(photo["kind"] == "image" for photo in placements))
        self.assertTrue(all(photo["path"] in expected for photo in placements if photo["kind"] == "image"))
        snapshot = self.store.output / "Range.book.json"
        studio.save(project, result["edit"], snapshot)
        imported, _ = studio.import_edit(snapshot)
        self.assertEqual(imported["settings"]["sampling_date_range"], state)

        self.store.project(project, settings={"sampling_date_range": {**state, "start": "2026-06-01", "end": "2026-06-01"}})
        saved = studio.load(project, "travel")
        with self.assertRaisesRegex(ValueError, "Widen or clear"):
            studio.task(project, "film", options, report)
        self.assertEqual(studio.load(project, "travel"), saved)
        self.store.project(project, settings={"sampling_date_range": {**state, "enabled": False}})
        with patch.object(studio, "analyzed", wraps=studio.analyzed) as analyzed:
            studio.task(project, "book", {"settings": fixture.settings}, report)
            self.assertEqual(len(analyzed.call_args.args[3]), 6)
        self.assertTrue(all(before == (path.read_bytes(), path.stat().st_mtime_ns)
                            for path, before in fixture.before.items()))

    def test_extended_source_window_plays_real_frames_in_each_render_profile(self):
        fixture = test_v7_book.BookV7Tests()
        fixture.store, fixture.source = self.store, self.source
        fixture.fixture()
        edit = fixture.film()
        project = fixture.project["id"]
        report = lambda *_: None
        edit["render"].update(width=640, height=360)
        fixture.studio.save(project, edit)
        normal = fixture.studio.task(project, "preview", {}, report)
        self.assertEqual(normal["preview_cache"]["rendered_shots"], 3)
        # The surviving second video used to start in the green part. The
        # deleted first slot is now filled by prepending 1 s of real footage.
        edit["clips"].pop(0)
        edit["clips"][0].update(source_in_ms=1300, duration_ms=2000, locked=True)
        fixture.studio.save(project, edit)

        paths = []
        for low in (False, True):
            result = fixture.studio.task(project, "preview", {"low_quality": low}, report)
            key = result["preview"].rsplit("/", 1)[1]
            paths.append(self.store.cache / "previews" / (key + ".mp4"))
            if not low:
                self.assertEqual((result["preview_cache"]["reused_shots"], result["preview_cache"]["rendered_shots"]), (1, 1))
        exported = fixture.studio.task(project, "export", {"mode": "video"}, report)
        paths.extend(Path(path) for path in exported["files"] if path.endswith(".mp4"))
        for path in paths:
            with self.subTest(path=path):
                for time, channel in ((300, 0), (1300, 1)):
                    image = open_frame(str(path), "video", time)
                    rgb = image.getpixel((image.width // 2, image.height // 2))
                    self.assertEqual(max(range(3), key=lambda index: rgb[index]), channel)
                metadata = probe(path)
                self.assertAlmostEqual(float(metadata["format"]["duration"]), 3, delta=.05)
                video = next(track for track in metadata["streams"] if track["codec_type"] == "video")
                self.assertEqual((int(video["nb_frames"]), video_color(video)), (72, ("sdr", 1, 1, 1, "limited")))
        self.assertEqual(fixture.studio.load(project, "travel")["clips"][0]["source_in_ms"], 1300)
        self.assertTrue(all(before == (path.read_bytes(), path.stat().st_mtime_ns)
                            for path, before in fixture.before.items()))

    def test_logo_formats_and_bounded_config(self):
        root = self.store.data.parent
        icons = self.store.data / "MyIcons"
        icons.mkdir()
        settings = root / "config.json"
        png = icons / "透明 logo.png"
        jpg, webp = icons / "logo.jpg", icons / "logo.webp"
        Image.new("RGBA", (90, 36), (20, 100, 60, 0)).save(png)
        for path in (jpg, webp):
            Image.new("RGB", (40, 80), "blue").save(path)
        disguised = icons / "disguised.jpg"
        disguised.write_bytes(png.read_bytes())
        outside = self.source / "logo.png"
        outside.write_bytes(png.read_bytes())
        def configure(value):
            settings.write_text(json.dumps({"LogoIcon": value, "smart_batch_size": 4}), encoding="utf-8")
        with patch("backend.core.ROOT", root), patch("backend.api.ROOT", root):
            for path, mime in ((png, "image/png"), (jpg, "image/jpeg"), (webp, "image/webp")):
                configure(str(path.relative_to(root)))
                self.assertEqual(api.configured_logo(), (path.resolve(), mime))
                self.assertEqual(api.config()["smart_batch_size"], 4)
            for value in ("", None, "data/MyIcons/missing.png", "data/MyIcons/bad.svg",
                          "data/MyIcons/../../source/logo.png", str(outside), "source/logo.png",
                          str(disguised.relative_to(root)), "data/MyIcons/logo.jpg:alternate"):
                configure(value)
                self.assertIsNone(api.configured_logo())
            configure("data/MyIcons/透明 logo.png")
            source, _ = api.configured_logo()
            with Image.open(source) as image:
                self.assertEqual((image.size, image.getpixel((0, 0))[3]), ((90, 36), 0))

    def test_photo_zoom_motion_and_final_frame_clock(self):
        width, height, frames, fps = 640, 360, 156, 30
        photo = self.source / "calibration.png"
        image = Image.new("RGB", (width, height), "black")
        ImageDraw.Draw(image).rectangle((497, 0, 505, height - 1), fill="white")
        image.save(photo)

        def motion(graph):
            output = command([executable("ffmpeg"), "-v", "error", "-i", str(photo),
                              "-filter_threads", "1", "-vf", graph + ",crop=640:2:0:178,format=gray",
                              "-frames:v", str(frames), "-threads", "1", "-f", "rawvideo", "-"])
            lines = np.frombuffer(output, dtype=np.uint8).reshape(frames, 2, width).mean(axis=1)
            return lines @ np.arange(width) / lines.sum(axis=1)

        previous = motion(f"format=yuv420p,zoompan=z='1+0.07*on/{frames}':"
                          f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}")
        progress = f"on/{frames - 1}"
        native_eased = motion(f"format=yuv420p,zoompan=z='1+0.04*({progress})*({progress})*(3-2*({progress}))':"
                              f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={width}x{height}:fps={fps}")
        updated = motion(film.photo_zoom(width, height, frames, fps))
        self.assertLess(updated[-1] - updated[0], .75 * (previous[-1] - previous[0]))
        self.assertLess(np.percentile(abs(np.diff(updated, n=2)), 95),
                        .7 * np.percentile(abs(np.diff(native_eased, n=2)), 95))

        fixture = test_incremental_preview.IncrementalPreviewTests()
        fixture.store, fixture.source = self.store, self.source
        fixture.fixture()
        edit = copy.deepcopy(fixture.edit)
        portrait = self.source / "portrait.png"
        image.transpose(Image.Transpose.ROTATE_90).save(portrait)
        edit["clips"][0].update(path=str(photo), motion=True, fit="crop", title="Landscape")
        edit["clips"][2].update(path=str(portrait), motion=True, fit="blur", rotation_degrees=180)
        edit["render"].update(fps=30)
        final = self.store.output / "animated.mp4"
        film.render_film(edit, final, self.store.cache)
        metadata = probe(final)
        video = next(track for track in metadata["streams"] if track["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"], int(video["nb_frames"])), (1920, 1080, 90))
        self.assertAlmostEqual(float(metadata["format"]["duration"]), 3.0, delta=.04)
        self.assertEqual(video_color(video), ("sdr", 1, 1, 1, "limited"))

