"""Launch a disposable TravelApp instance with deterministic V6 editor fixtures."""
import argparse
import json
import tempfile
from pathlib import Path

from PIL import Image
import uvicorn

from backend.api import create_app
from backend.core import ROOT, Store, command, executable
from backend.film import audio_info, generate_film
from backend.media import media_rows, scan
from backend.sampling import analyze_library
from backend.studio import Studio
from tests.test_film import music_file


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--v8", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".v6-ui-") as temporary:
        root = Path(temporary)
        source = root / "source"
        source.mkdir()
        store = Store(root / "data", root / "cache", root / "output", source)
        photo = source / "IMG_20260101_100000.JPG"
        Image.new("RGB", (300, 500), "#3f88bb").save(photo)
        for name, codec in (("IMG_20260101_110000.mp4", "libx264"), ("IMG_20260101_120000.MOV", "libx265")):
            settings = ["-x265-params", "pools=1:frame-threads=1"] if codec == "libx265" else []
            command([executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24",
                     "-t", "8", "-c:v", codec, *settings, "-color_primaries", "bt709", "-color_trc", "bt709",
                     "-colorspace", "bt709", "-color_range", "tv", str(source / name)])
        if args.v8:
            Image.new("RGB", (480, 270), "orange").save(source / "IMG_20260102_100000.JPG")
            Image.new("RGB", (480, 270), "purple").save(source / "undated.png")
        track = music_file(root / "Música 旅行.wav", 12)
        project = store.project(name="Existing V7.9 project" if args.v8 else "Existing V5 project", folders=[source])
        scan(store, project["id"])
        studio = Studio(store)
        items, errors = analyze_library(store, studio.available(project["id"]))
        assert not errors, errors
        music = {**audio_info(track), "start_ms": 500, "end_ms": 6500}
        edit = generate_film(project, items, music, "Dynamic")
        edit["render"].update(width=640, height=360, fps=24)
        if args.v8:
            store.project(project["id"], settings={"shot_plan": {"mode": "auto"}})
        studio.save(project["id"], edit)
        print("FIXTURES " + json.dumps({"track": str(track), "project": project["id"], "root": str(root)}), flush=True)
        protected = {file: (file.stat().st_size, file.stat().st_mtime_ns) for file in [track, *source.iterdir()]}
        try:
            uvicorn.run(create_app(store), host="127.0.0.1", port=args.port, log_level="warning")
        finally:
            assert protected == {file: (file.stat().st_size, file.stat().st_mtime_ns) for file in protected}


if __name__ == "__main__":
    main()
