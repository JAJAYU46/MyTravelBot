"""Record matched samples from TravelApp's actual preview and export paths."""

import argparse
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np

from backend import film
from backend.core import ROOT, Store, command, executable
from backend.media import duration_of, probe
from backend.studio import Studio
from tests.test_film import music_file


def metadata(path):
    with av.open(str(path)) as container:
        track = container.streams.video[0]
        context = track.codec_context
        frame = next(container.decode(track))
        return {"codec": context.name, "pixel_format": context.format.name, "width": context.width,
                "height": context.height, "primaries": context.color_primaries, "transfer": context.color_trc,
                "matrix": context.colorspace, "range": context.color_range,
                "frame_side_data": [str(kind) for kind in frame.side_data], "profile": context.profile}


def frame(path, at, target):
    args = [executable("ffmpeg"), "-v", "error", "-ss", str(at), "-i", str(path), "-map", "0:v:0",
            "-vf", "scale=160:90", "-threads", "1", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    from PIL import Image
    pixels = Image.frombytes("RGB", (160, 90), command(args))
    pixels.save(target)
    cropped = np.asarray(pixels, dtype=float)[20:70, 28:132]
    return cropped


def run(folder):
    source = ROOT / "TravelMedia" / "InNorway20251201"
    sdr = source / "PPNH6607.MP4"
    hdr = source / "IMG_0216.MOV"
    before = {source: (source.stat().st_size, source.stat().st_mtime_ns) for source in (sdr, hdr)}
    track = music_file(folder / "soundtrack.wav", 4)
    with tempfile.TemporaryDirectory(dir=folder, prefix="studio-") as temp:
        scratch = Path(temp)
        studio = Studio(Store(scratch / "data", scratch / "cache", folder, ROOT / "TravelMedia"))
        project = studio.store.project(name="Mixed color diagnostics", folders=[source])
        clips = []
        for index, file in enumerate((sdr, hdr)):
            data = probe(file)
            stream = next(record for record in data["streams"] if record["codec_type"] == "video")
            record = {"id": str(index), "path": str(file), "kind": "video", "duration_ms": int(duration_of(data, stream) * 1000)}
            clips.append(film.make_clip(record, 1200))
        edit = {"schema_version": 1, "kind": "travel", "project_id": project["id"], "folders": project["folders"],
                "music": {**film.audio_info(track), "start_ms": 500, "end_ms": 2900},
                "style": "Dynamic", "audio_analysis": {"beats": [], "energy": [], "tempo": None}, "clips": clips,
                "snap": True, "seed": 0, "render": {"width": 1920, "height": 1080, "fps": 30}}
        studio.save(project["id"], edit)
        commands = []
        original = film.ffmpeg
        def capture(args, checkpoint):
            commands.append([executable("ffmpeg"), *args])
            return original(args, checkpoint)
        with patch("backend.film.ffmpeg", side_effect=capture):
            preview_result = studio.task(project["id"], "preview", {}, lambda *_: None)
            preview = folder / "playback-preview.mp4"
            preview.write_bytes((studio.store.cache / "previews" / (preview_result["preview"].split("/")[-1] + ".mp4")).read_bytes())
            outcome = studio.task(project["id"], "export", {"mode": "video"}, lambda *_: None)
        final = Path(next(path for path in outcome["files"] if path.endswith(".mp4")))
        result = {"input": {p.name: metadata(p) for p in (sdr, hdr)}, "preview": metadata(preview),
                  "final": metadata(final), "final_path": str(final), "comparisons": {}, "commands": commands}
        for index, filename in enumerate((sdr, hdr)):
            when = .55 + 1.2 * index
            source_pixels = frame(filename, .55, folder / f"{index}-source.png")
            preview_pixels = frame(preview, when, folder / f"{index}-preview.png")
            final_pixels = frame(final, when, folder / f"{index}-final.png")
            error = lambda x, y: round(float(np.abs(x-y).mean()), 2)
            result["comparisons"][filename.name] = {
                "source_rgb_mean": round(float(source_pixels.mean()), 2),
                "final_rgb_mean": round(float(final_pixels.mean()), 2),
                "preview_vs_export_rgb_mae": error(preview_pixels, final_pixels),
                "source_vs_export_rgb_mae": error(source_pixels, final_pixels),
            }
        assert before == {source: (source.stat().st_size, source.stat().st_mtime_ns) for source in before}
        (folder / "diagnostics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps({key:value for key,value in result.items() if key != "commands"}, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", choices=["baseline", "corrected"])
    args = parser.parse_args()
    folder = ROOT / "output" / ("v6-color-" + args.label)
    folder.mkdir(parents=True, exist_ok=True)
    run(folder)
