"""Exercise the real travel collection without creating anything in TravelMedia."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from pypdf import PdfReader
from pptx import Presentation

from backend.core import ROOT, Store
from backend.film import audio_info, positions
from backend.media import media_rows, probe
from backend.studio import Studio
from tests.test_film import music_file


def snapshot(source):
    return {p.relative_to(source).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in source.rglob("*") if p.is_file()}


def run(store, studio):
    original = snapshot(store.source)
    norway = store.source / "InNorway20251201" / "2"
    poland = store.source / "InPoland20260101"
    music = store.output / "validation-music.wav"
    music_path = music if music.is_file() else music_file(music, 12)
    music = {**audio_info(music_path), "start_ms": 500, "end_ms": 9500}
    settings = {"title": "Travel Memories", "pages": 6, "density": 2, "size": "A5",
                "orientation": "landscape", "theme": "Alpine", "grouping": "folder", "captions": True}

    def task(project, action, options=None):
        report = lambda done, total, message: print(f"{action} {done}/{total} {message}", flush=True) if (
            message and (done == 0 or "Muxing" in message)) else None
        return studio.task(project["id"], action, options or {}, report)

    def reopen(path, kind):
        project, data = studio.import_edit(path)
        assert data == studio.load(project["id"], kind)
        return data

    def video(project, mode, trim):
        edit = task(project, "film", {"music": trim, "style": mode})["edit"]
        assert len(edit["clips"]) >= 2
        edit["clips"][0]["duration_ms"] -= 200
        edit["clips"][1]["duration_ms"] += 200
        cut = edit["clips"][0]["duration_ms"]
        edit["clips"][0].update(title="Edited opening", locked=True)
        positions(edit["clips"])
        studio.save(project["id"], edit)
        return cut

    def book(project):
        edit = task(project, "book", {"settings": settings})["edit"]
        edit["pages"][1]["caption"] = "Edited in the validation workflow"
        studio.save(project["id"], edit)
        return edit

    def export(project, mode):
        result = task(project, "export", {"mode": mode})
        paths = {Path(path).suffix: Path(path) for path in result["files"]}
        if ".mp4" in paths:
            data = probe(paths[".mp4"])
            assert {stream["codec_name"] for stream in data["streams"]} == {"h264", "aac"}
            assert abs(float(data["format"]["duration"]) - 9) <= .08
        if ".pdf" in paths:
            pdf = PdfReader(paths[".pdf"])
            assert "Edited in the validation workflow" in pdf.pages[1].extract_text()
        if ".pptx" in paths:
            deck = Presentation(paths[".pptx"])
            assert any(shape.shape_type == 13 for slide in deck.slides for shape in slide.shapes)
        print(mode, json.dumps(result["files"]), flush=True)
        return result["files"]

    try:
        project = store.project(name="Scenario A Combined", folders=[norway, poland])
        first = task(project, "scan")
        assert first["new"] > 0 and not first["errors"]
        cut = video(project, "Dynamic", music)
        deck = book(project)
        for path in export(project, "combined"):
            if path.endswith(".travel.json"):
                assert reopen(path, "travel")["clips"][0]["duration_ms"] == cut
            if path.endswith(".book.json"):
                assert reopen(path, "book")["pages"] == deck["pages"]

        second = store.project(name="Scenario B Film", folders=[poland])
        result = task(second, "scan")
        assert result["reused"] > 0 and result["new"] == 0
        cut = video(second, "Dynamic", {**music, "start_ms": 750, "end_ms": 9750})
        paths = export(second, "video")
        assert reopen(next(path for path in paths if path.endswith(".travel.json")), "travel")["clips"][1]["timeline_ms"] == cut

        third = store.project(name="Scenario C Book", folders=[poland])
        assert task(third, "scan")["reused"] > 0
        book(third)
        assert studio.load(third["id"], "travel") is None
        files = export(third, "book")
        assert reopen(next(path for path in files if path.endswith(".book.json")), "book")["pages"]
        assert not any(path.endswith(".mp4") for path in export(third, "pdf"))

        fourth = store.project(name="Scenario D Scan", folders=[store.source, poland])
        complete = task(fourth, "scan")
        assert not complete["errors"]
        count = len(media_rows(store, fourth["id"]))
        assert count == len(original)
        assert task(fourth, "scan")["reused"] == count
        with TemporaryDirectory(prefix="travel-scanner-") as folder:
            extra = Path(folder) / "test.JPG"
            Image.new("RGB", (48, 48), "navy").save(extra)
            store.project(fourth["id"], folders=[store.source, folder])
            result = task(fourth, "scan")
            assert result["new"] == 1 and result["reused"] == count
        assert studio.load(project["id"], "travel")["clips"]
    finally:
        assert original == snapshot(store.source), "A source path, size, or modification time changed."
    print(f"PASS scenarios A–D. Source file paths, sizes, and mtimes unchanged for {len(original)} files.", flush=True)


if __name__ == "__main__":
    (ROOT / "cache").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT / "cache", prefix="e2e-") as work:
        base = Path(work)
        test_store = Store(base / "data", base / "cache", ROOT / "output" / "validation", ROOT / "TravelMedia")
        run(test_store, Studio(test_store))
