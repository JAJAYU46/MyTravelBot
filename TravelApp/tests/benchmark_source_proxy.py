"""Time each source-proxy quality on the same original in an isolated app cache."""
import argparse
import json
import tempfile
import time
from pathlib import Path

from backend.core import ROOT, Store
from backend.media import inspect, probe
from backend.previews import source_preview


def benchmark(source):
    initial = source.stat()
    item = {"id": str(source), "path": str(source), "size": initial.st_size, "mtime": initial.st_mtime_ns,
            **inspect(source, initial)}
    work = ROOT / "cache"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work, prefix="source-benchmark-") as temporary:
        root = Path(temporary)
        store = Store(root / "data", root / "cache", root / "output")
        for low in (False, True):
            for warm in (False, True):
                start = time.perf_counter()
                proxy, _ = source_preview(store, item, low=low)
                elapsed = time.perf_counter() - start
                data = probe(proxy)
                video = next(track for track in data["streams"] if track["codec_type"] == "video")
                print(json.dumps({"quality": "low" if low else "normal", "warm": warm,
                                  "seconds": round(elapsed, 3), "width": video["width"], "height": video["height"],
                                  "duration": data["format"]["duration"]}), flush=True)
    final = source.stat()
    assert (final.st_size, final.st_mtime_ns) == (initial.st_size, initial.st_mtime_ns)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    benchmark(parser.parse_args().source.resolve(strict=True))
