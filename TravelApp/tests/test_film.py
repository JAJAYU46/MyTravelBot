import math
import struct
import unittest
import wave

from backend.core import command, executable
from backend.film import audio_info, generate_film, music_features, render_film, trim_range, validate_film
from backend.media import media_rows, probe, scan
from backend.sampling import analyze_library
from tests import test_media


def music_file(path, seconds=7):
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        file.writeframes(b"".join(struct.pack("<h", int(18000 * math.sin(2 * math.pi * 190 * index / 8000)
                                                       * math.exp(-(index % 4000) / 250)))
                                  for index in range(8000 * seconds)))
    return path


class FilmTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp
    image = test_media.MediaTests.image

    def test_short_and_long_music_and_invalid_ranges(self):
        if not executable("ffmpeg", required=False):
            self.skipTest("FFmpeg is unavailable")
        track = music_file(self.store.data / "music.wav", 30)
        music = audio_info(track)
        self.assertEqual(music["length_ms"], 30_000)
        for start, end in ((-1, 1000), (990, 1000), (2000, 1000), (0, 31_000)):
            with self.assertRaises(ValueError):
                trim_range({**music, "start_ms": start, "end_ms": end})
        self.assertTrue(music_features(track, 0, 100)["energy"])
        self.assertGreater(len(music_features(track, 1000, 29000)["beats"]), 40)
        mp3 = self.store.data / "music.mp3"
        command([executable("ffmpeg"), "-v", "error", "-i", str(track), "-t", "5", "-c:a", "libmp3lame", str(mp3)])
        self.assertAlmostEqual(audio_info(mp3)["length_ms"], 5000, delta=150)
        self.assertGreater(len(music_features(mp3, 250, 4250)["beats"]), 4)

    def test_mixed_timeline_render(self):
        ffmpeg = executable("ffmpeg", required=False)
        if not ffmpeg:
            self.skipTest("FFmpeg is unavailable")
        self.image(self.source / "A" / "Trip.JPG", "2025:11:20 10:10:10")
        movie = self.source / "B" / "clip.MOV"
        movie.parent.mkdir()
        command([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=20",
                 "-f", "lavfi", "-i", "sine=frequency=420:sample_rate=48000",
                 "-t", "2", "-c:v", "libx264", "-c:a", "aac", "-movflags", "use_metadata_tags",
                 "-metadata", "com.apple.quicktime.creationdate=2025-11-21T13:00:00Z", str(movie)])
        (self.source / "broken.MP4").write_bytes(b"bad")
        project = self.store.project(folders=[self.source])
        scan(self.store, project["id"])
        rows = media_rows(self.store, project["id"])
        self.assertEqual([row["kind"] for row in rows], ["image", "video", None])
        self.assertEqual(rows[1]["day"], "2025-11-21")
        items, errors = analyze_library(self.store, [row for row in rows if row["kind"]])
        self.assertFalse(errors)
        self.assertLessEqual(items[1]["analysis"]["highlights"][0]["end_ms"], 2000)
        track = music_file(self.store.data / "music.wav")
        music = {**audio_info(track), "start_ms": 500, "end_ms": 5500}
        self.assertGreater(len(music_features(track, 500, 5500)["beats"]), 3)
        film = generate_film(project, items, music, "Dynamic")
        self.assertEqual(len(film["clips"]), 2)
        self.assertEqual(film["duration_ms"], 5000)
        film["clips"].reverse()
        film["clips"][0]["duration_ms"] -= 200
        film["clips"][1]["duration_ms"] += 200
        film["render"].update(width=320, height=180, fps=24, ambient=True)
        film["clips"][0]["fit"] = "blur"
        film["clips"][1].update(motion=True, transition="soft")
        validate_film(film)
        output = self.store.output / "test.mp4"
        render_film(film, output, self.store.cache)
        result = probe(output)
        self.assertAlmostEqual(float(result["format"]["duration"]), 5, delta=.08)
        self.assertEqual({stream["codec_name"] for stream in result["streams"]}, {"h264", "aac"})
