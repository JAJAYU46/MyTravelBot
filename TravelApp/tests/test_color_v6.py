import json
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from backend.colors import has_filters, video_color, video_normalization, video_track
from backend.core import command, executable
from backend.film import audio_info, make_clip, validate_film
from backend.media import duration_of, probe
from backend.studio import Studio
from tests import test_media
from tests.test_film import music_file


class ColorTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp

    def video(self, name, codec, vf="", tags=None, source="testsrc2=size=160x90:rate=24"):
        target = self.source / name
        encoder = ["-x265-params", "pools=1:frame-threads=1:log-level=error"] if codec == "libx265" else ["-threads", "1"]
        command([executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", source, "-t", "2",
                 *(["-vf", vf] if vf else []), "-c:v", codec, *encoder, *(tags or []), str(target)])
        return target

    def clip(self, source, length=750, rotation=None, start=0, kind="video", transition="cut"):
        item = {"id": source.name, "path": str(source), "kind": kind}
        if kind == "video":
            data = probe(source)
            item["duration_ms"] = round(duration_of(data, video_track(data)) * 1000)
        clip = make_clip(item, length, transition=transition)
        clip.update(fit="fit", source_in_ms=start,
                    source_out_ms=min(item.get("duration_ms", 0), start + length))
        if rotation is not None:
            clip["rotation_degrees"] = rotation
        return clip

    def export(self, clips, with_preview=False):
        studio = Studio(self.store)
        project = self.store.project(name="V6 colors", folders=[self.source])
        track = music_file(self.store.data / "track.wav", 12)
        length = sum(clip["duration_ms"] for clip in clips)
        body = {"schema_version": 1, "kind": "travel", "style": "Dynamic", "clips": clips,
                "music": {**audio_info(track), "start_ms": 500, "end_ms": 500 + length},
                "snap": True, "seed": 0, "audio_analysis": {"beats": [], "energy": [], "tempo": None},
                "render": {"width": 160, "height": 90, "fps": 24}}
        saved = studio.save(project["id"], body)
        self.assertEqual(studio.load(project["id"], "travel"), saved)
        final = studio.task(project["id"], "export", {"mode": "video"}, lambda *_: None)
        result = Path(next(path for path in final["files"] if path.endswith(".mp4")))
        preview = None
        if with_preview:
            outcome = studio.task(project["id"], "preview", {}, lambda *_: None)
            preview = self.store.cache / "previews" / (outcome["preview"].rsplit("/", 1)[1] + ".mp4")
        data = probe(result)
        self.assertEqual(video_color(video_track(data)), ("sdr", 1, 1, 1, "limited"))
        self.assertEqual(video_track(data)["pix_fmt"], "yuv420p")
        self.assertEqual({s["codec_name"] for s in data["streams"]}, {"aac", "h264"})
        audio = next(s for s in data["streams"] if s["codec_type"] == "audio")
        self.assertAlmostEqual(duration_of(data, audio), length / 1000, delta=.07)
        self.assertAlmostEqual(float(data["format"]["duration"]), length / 1000, delta=.07)
        return result, preview

    def frame(self, source, timestamp):
        pixels = command([executable("ffmpeg"), "-v", "error", "-ss", f"{timestamp:.3f}", "-i", str(source),
                          "-vf", "scale=160:90", "-frames:v", "1", "-threads", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
        return np.frombuffer(pixels, dtype=np.uint8).reshape(90, 160, 3).astype(float)

    def test_classification_never_uses_suffix_codec_or_bit_depth_as_hdr_signal(self):
        unknown = {"codec_name": "hevc", "pix_fmt": "yuv420p10le", "color_transfer": 2}
        self.assertEqual(video_color(unknown)[0], "unknown")
        self.assertNotIn("tonemap", video_normalization(unknown)[0])
        self.assertNotIn("tonemap", video_normalization({**unknown, "color_transfer": "bt709"})[0])
        with self.assertRaisesRegex(ValueError, "Dolby Vision"):
            video_normalization({**unknown, "side_data_list": [{"dv_profile": 5}]})

    def test_mixed_sources_sdr_range_hdr_tone_mapping_and_transition_regression(self):
        encoders = command([executable("ffmpeg"), "-encoders"]).decode("utf-8", "replace")
        if "libx265" not in encoders or not has_filters("tonemap", "zscale"):
            self.skipTest("Mixed fixtures require FFmpeg with libx265, zscale and tonemap.")
        sdr_tags = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
        sdr = self.video("full-range.mp4", "libx264", "scale=in_range=limited:out_range=full,format=yuvj420p",
                         [*sdr_tags, "-color_range", "pc"])
        hevc = self.video("sdr-hevc.mov", "libx265", tags=[*sdr_tags, "-color_range", "tv"])
        ramp = "format=yuv420p10le,geq=lum='64+810*X/W':cb=512:cr=512"
        def hdr(name, transfer):
            signals = f"setparams=range=limited:color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc"
            return self.video(name, "libx265", f"{ramp},{signals}",
                              ["-color_primaries", "bt2020", "-color_trc", transfer,
                               "-colorspace", "bt2020nc", "-color_range", "tv",
                               "-x265-params", f"pools=1:frame-threads=1:colorprim=bt2020:transfer={transfer}:colormatrix=bt2020nc"])
        hlg = hdr("hlg.mov", "arib-std-b67")
        pq = hdr("pq.mp4", "smpte2084")
        unknown = self.video("untagged.mp4", "libx264")
        jpg, png = self.source / "photo.JPG", self.source / "photo.PNG"
        Image.new("RGB", (160, 90), (114, 155, 70)).save(jpg)
        Image.new("RGB", (161, 91), (84, 53, 165)).save(png)
        sources = [sdr, hevc, hlg, pq, sdr, jpg, png, hlg, unknown]
        clips = [self.clip(source, kind="image" if source in (jpg, png) else "video",
                           transition="cut" if not index else "soft") for index, source in enumerate(sources)]
        out, preview = self.export(clips, with_preview=True)
        for index, source in ((0, sdr), (1, hevc)):
            source_frame = self.frame(source, .50)
            final_frame = self.frame(out, .75 * index + .50)
            self.assertLess(float(np.abs(source_frame - final_frame).mean()), 6)
        for index, source in ((2, hlg), (3, pq)):
            branch, _ = video_normalization(video_track(probe(source)))
            self.assertIn("tonemap=", branch)
            timestamp = .75 * index + .50
            final = self.frame(out, timestamp)
            self.assertLess(float(np.abs(final - self.frame(preview, timestamp)).mean()), 6)
            self.assertGreater(float(final[20:70, 127:145].mean() - final[20:70, 90:105].mean()), 5)
            self.assertLess(float((final >= 254).mean()), .08, source.name)

    def test_quicktime_display_rotation_then_manual_rotation(self):
        image = self.source / "quarters.png"
        fixture = Image.new("RGB", (160, 90), "red")
        ImageDraw.Draw(fixture).rectangle((80, 0, 159, 89), fill="blue")
        fixture.save(image)
        raw, angled = self.source / "raw.mov", self.source / "angled.mov"
        binary = executable("ffmpeg")
        command([binary, "-v", "error", "-loop", "1", "-i", str(image), "-t", "1",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", str(raw)])
        command([binary, "-v", "error", "-display_rotation", "90", "-i", str(raw), "-c", "copy", str(angled)])
        baseline = self.frame(angled, .5)
        self.assertNotEqual(int(baseline[15, 80].argmax()), int(baseline[75, 80].argmax()))
        rendered, _ = self.export([self.clip(angled, rotation=90)])
        rotated = self.frame(rendered, .5)
        self.assertEqual(int(rotated[45, 40].argmax()), 0)
        self.assertEqual(int(rotated[45, 120].argmax()), 2)

    def test_rotation_states_photo_exif_and_slip(self):
        image = self.source / "orientation.jpg"
        fixture = Image.new("RGB", (160, 90), "red")
        ImageDraw.Draw(fixture).rectangle((80, 0, 159, 89), fill="blue")
        exif = Image.Exif()
        exif[274] = 3
        fixture.save(image, exif=exif)
        first = self.source / "slip-source.mp4"
        command([executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=red:s=160x90:r=24:d=1",
                 "-f", "lavfi", "-i", "color=lime:s=160x90:r=24:d=1.5", "-filter_complex",
                 "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", "-threads", "1", str(first)])
        clips = [self.clip(image, rotation=rotation, kind="image") for rotation in (0, 90, 180, 270)]
        clips.append(self.clip(first, start=1250))
        path, _ = self.export(clips)
        checks = [(.5, 45, 55, 2), (1.25, 15, 80, 2), (2, 45, 55, 0), (2.75, 15, 80, 0), (3.5, 45, 80, 1)]
        for moment, y, x, expected in checks:
            self.assertEqual(int(self.frame(path, moment)[y, x].argmax()), expected)
        self.assertTrue(first.is_file())
        self.assertEqual(json.loads(next(path.parent.glob("*.travel.json")).read_text())["clips"][-1]["source_in_ms"], 1250)
