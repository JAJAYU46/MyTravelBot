"""Measure cold, identical, and single-rotation preview builds in an isolated cache."""

import argparse
import copy
import json
import tempfile
import time
from pathlib import Path

from backend.core import ROOT, Store
from backend.studio import Studio


def benchmark(portable, shot_count, low=False):
    work = ROOT / "cache"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work, prefix="preview-benchmark-") as temporary:
        root = Path(temporary)
        studio = Studio(Store(root / "data", root / "cache", root / "output"))
        project, edit = studio.import_edit(portable)
        if shot_count:
            original = edit["clips"]
            length = min(500, (edit["music"]["length_ms"] - edit["music"]["start_ms"]) // shot_count)
            edit["music"]["end_ms"] = edit["music"]["start_ms"] + length * shot_count
            edit["clips"] = []
            for index in range(shot_count):
                shot = copy.deepcopy(original[index % len(original)])
                shot.update(id=str(index), duration_ms=length, title=f"Shot {index + 1}")
                edit["clips"].append(shot)

        def build(label):
            studio.save(project["id"], edit)
            start = time.perf_counter()
            result = studio.task(project["id"], "preview", {"low_quality": low}, lambda *_: None)
            print(json.dumps({"build": label, "seconds": round(time.perf_counter() - start, 3),
                              **result["preview_cache"]}), flush=True)

        print(json.dumps({"shots": len(edit["clips"]), "preview_width": 160 if low else 640}), flush=True)
        build("cold")
        build("warm")
        shot = edit["clips"][min(7, len(edit["clips"]) - 1)]
        shot["rotation_degrees"] = (shot.get("rotation_degrees", 0) + 90) % 360
        build("single-shot rotation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("portable", type=Path)
    parser.add_argument("--shots", type=int)
    parser.add_argument("--low-quality", action="store_true")
    args = parser.parse_args()
    benchmark(args.portable, args.shots, args.low_quality)
