import copy
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from backend import film
from backend.core import command, executable
from backend.jobs import Cancelled
from backend.media import probe
from backend.preview_cache import PreviewCache
from backend.studio import Studio
from tests import test_media
from tests.test_film import music_file


class IncrementalPreviewTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp

    def fixture(self):
        self.studio = Studio(self.store)
        self.project = self.store.project(name="Incremental preview", folders=[self.source])["id"]
        track = music_file(self.store.data / "soundtrack.wav", 6)
        first, second = self.source / "first.jpg", self.source / "second.png"
        Image.new("RGB", (160, 90), "navy").save(first)
        Image.new("RGB", (160, 90), "orange").save(second)
        video = self.source / "scene.mp4"
        command([executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24",
                 "-f", "lavfi", "-i", "sine=frequency=480:sample_rate=48000", "-t", "3",
                 "-c:v", "libx264", "-threads", "1", "-c:a", "aac", str(video)])
        items = [{"id": str(index), "path": str(path), "kind": kind, "duration_ms": 3000}
                 for index, (path, kind) in enumerate(((first, "image"), (video, "video"), (second, "image")))]
        clips = [film.make_clip(item, milliseconds) for item, milliseconds in zip(items, (750, 1000, 1250))]
        self.edit = {"schema_version": 1, "kind": "travel", "style": "Diary", "clips": clips,
                     "music": {**film.audio_info(track), "start_ms": 500, "end_ms": 3500},
                     "snap": True, "seed": 0, "audio_analysis": {"beats": [], "energy": [], "tempo": None},
                     "render": {"width": 1920, "height": 1080, "fps": 24, "ambient": True}}

    def build(self, reused, rendered, *, full=False, report=lambda *_: None):
        self.studio.save(self.project, self.edit)
        result = self.studio.task(self.project, "preview", {}, report)
        stats = result["preview_cache"]
        self.assertEqual((stats["reused_shots"], stats["rendered_shots"], stats["full_cache_hit"]),
                         (reused, rendered, full))
        path = self.store.cache / "previews" / (result["preview"].rsplit("/", 1)[1] + ".mp4")
        return path, stats

    def decode_hashes(self, path):
        return command([executable("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0:v:0",
                        "-map", "0:a:0", "-threads", "1", "-f", "framemd5", "-"])

    def test_selective_invalidation_and_audio_equivalence(self):
        self.fixture()
        cold, initial = self.build(0, 3)
        self.assertEqual(initial["rendered_ambient"], 3)
        with patch("backend.film.ffmpeg", side_effect=AssertionError("whole preview should be cached")):
            self.assertEqual(self.build(0, 0, full=True)[0], cold)
            self.edit["snap"] = False
            self.edit["clips"][0]["locked"] = True
            self.assertEqual(self.build(0, 0, full=True)[0], cold)

        shot = self.edit["clips"][1]
        for fields in ({"title": "Edited title"}, {"fit": "crop"}, {"rotation_degrees": 90},
                       {"source_in_ms": 500, "source_out_ms": 1500}, {"transition": "soft"}):
            shot.update(fields)
            _, stats = self.build(2, 1)
            self.assertEqual(stats["rendered_ambient"], int("source_in_ms" in fields))

        self.edit["clips"].reverse()
        self.build(3, 0)
        self.edit["clips"][0]["duration_ms"] -= 250
        self.edit["clips"][1]["duration_ms"] += 250
        self.build(1, 2)
        self.edit["music"].update(start_ms=750, end_ms=3750)
        incremental, stats = self.build(3, 0)
        self.assertEqual(stats["reused_ambient"], 3)
        baseline = self.store.output / "uncached.mp4"
        film.render_film(copy.deepcopy(self.edit), baseline, self.store.cache, preview=True)
        self.assertEqual(self.decode_hashes(incremental), self.decode_hashes(baseline))
        data = probe(incremental)
        self.assertAlmostEqual(float(data["format"]["duration"]), 3.0, delta=.04)
        self.assertEqual(next(s for s in data["streams"] if s["codec_type"] == "video")["nb_frames"], 72)
        exported = self.studio.task(self.project, "export", {"mode": "video"}, lambda *_: None)
        export = Path(next(path for path in exported["files"] if path.endswith(".mp4")))
        track = next(s for s in probe(export)["streams"] if s["codec_type"] == "video")
        self.assertEqual((track["width"], track["height"]), (1920, 1080))

    def test_damage_cancellation_and_concurrent_build(self):
        self.fixture()
        def cancel_after_first(done, total, message):
            if message and message.startswith("Rendering shot 2"):
                raise Cancelled()
        with self.assertRaises(Cancelled):
            self.build(0, 0, report=cancel_after_first)
        self.assertEqual(len(list((self.store.cache / "preview-shots").glob("*.mp4"))), 1)
        self.assertFalse(list((self.store.cache / "previews").glob("*.mp4")))
        self.assertFalse([p for p in self.store.cache.iterdir() if p.name.startswith("tmp")])

        self.studio.save(self.project, self.edit)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(self.studio.task, self.project, "preview", {}, lambda *_: None) for _ in range(2)]
            a, b = [task.result(timeout=45) for task in jobs]
        self.assertEqual(a["preview"], b["preview"])
        self.assertEqual(sorted([a["preview_cache"]["rendered_shots"], b["preview_cache"]["rendered_shots"]]), [0, 2])

        _, shots, _ = film.preview_plan(self.edit)
        cached = self.store.cache / "preview-shots" / (shots[0][0] + ".mp4")
        data = cached.read_bytes()
        cached.write_bytes(bytes([data[0] ^ 1]) + data[1:])
        self.edit["music"].update(start_ms=600, end_ms=3600)
        path, _ = self.build(2, 1)
        path.write_bytes(b"broken")
        self.build(3, 0)
        photo = Path(self.edit["clips"][0]["path"])
        Image.new("RGB", (160, 90), "purple").save(photo)
        self.build(2, 1)

    def test_low_quality_has_independent_video_cache_and_keeps_ambient(self):
        self.fixture()
        normal, _ = self.build(0, 3)
        def low():
            return self.studio.task(self.project, "preview", {"low_quality": True}, lambda *_: None)
        small = low()
        self.assertEqual(small["preview_cache"]["rendered_shots"], 3)
        self.assertEqual(small["preview_cache"]["reused_ambient"], 3)
        path = normal.parent / (small["preview"].rsplit("/", 1)[1] + ".mp4")
        self.assertNotEqual(path, normal)
        track = next(stream for stream in probe(path)["streams"] if stream["codec_type"] == "video")
        self.assertEqual((track["width"], track["height"]), (160, 90))
        self.assertTrue(low()["preview_cache"]["full_cache_hit"])
        first = self.edit["clips"][0]
        first["rotation_degrees"] = 90
        self.studio.save(self.project, self.edit)
        edited = low()["preview_cache"]
        self.assertEqual((edited["reused_shots"], edited["rendered_shots"]), (2, 1))
        self.build(2, 1)
        self.assertEqual(film.render_dimensions({"width": 1080, "height": 1920}, True, True), (90, 160))

    def test_animated_photo_keeps_its_last_frame_in_both_preview_qualities(self):
        self.fixture()
        shot = self.edit["clips"][0]
        shot.update(duration_ms=5200, motion=True, transition="soft")
        self.edit["clips"] = [shot]
        self.edit["music"]["end_ms"] = self.edit["music"]["start_ms"] + 5200
        self.edit["render"].update(fps=30, ambient=False)
        self.studio.save(self.project, self.edit)
        for low in (False, True):
            with self.subTest(low_quality=low):
                result = self.studio.task(self.project, "preview", {"low_quality": low}, lambda *_: None)
                preview = self.store.cache / "previews" / (result["preview"].rsplit("/", 1)[1] + ".mp4")
                video = next(track for track in probe(preview)["streams"] if track["codec_type"] == "video")
                self.assertEqual(int(video["nb_frames"]), 156)

    def test_cache_budget_evicts_the_oldest_artifact(self):
        cache = PreviewCache(self.store.cache)
        scratch = self.store.cache / "scratch"
        old, new = [cache.shots / ((code * 64) + ".mp4") for code in ("a", "b")]
        for target in (old, new):
            scratch.write_bytes(b"fake")
            cache.publish(scratch, target, lambda: None)
        os.utime(cache.receipt(old), (1, 1))
        with patch("backend.preview_cache.SHOT_BUDGET", 4):
            cache.prune()
        self.assertFalse(old.exists())
        self.assertFalse(cache.receipt(old).exists())
        self.assertTrue(cache.valid(new, lambda: None))

    def test_reorder_accounts_for_frame_quantization_and_versions(self):
        self.fixture()
        clips = self.edit["clips"]
        for clip, duration in zip(clips, (730, 990, 1280)):
            clip["duration_ms"] = duration
        first, old, _ = film.preview_plan(self.edit)
        clips[:] = [clips[2], clips[0], clips[1]]
        after, new, _ = film.preview_plan(self.edit)
        self.assertNotEqual(first, after)
        fps = self.edit["render"]["fps"]
        old_ms = [730, 990, 1280]
        reordered = [2, 0, 1]
        old_start = [0, 730, 1720]
        new_start = [0, 1280, 2010]
        for position, previous in enumerate(reordered):
            old_frames = round((old_start[previous] + old_ms[previous]) * fps / 1000) - round(old_start[previous] * fps / 1000)
            new_frames = round((new_start[position] + old_ms[previous]) * fps / 1000) - round(new_start[position] * fps / 1000)
            self.assertEqual(old[previous][0] == new[position][0], old_frames == new_frames)
        self.assertNotEqual(old[0][0], new[1][0])
        with patch("backend.film.COLOR_VERSION", film.COLOR_VERSION + 1):
            self.assertTrue(set(p[0] for p in new).isdisjoint(p[0] for p in film.preview_plan(self.edit)[1]))

