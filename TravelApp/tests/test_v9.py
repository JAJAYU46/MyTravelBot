import copy
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from backend.core import FOCUS_LABELS, command, executable, sampling_focus
from backend.film import audio_info, generate_film, preview_plan, validate_film
from backend.media import correction, scan
from backend.sampling import analyze_library, focus_boost, focus_candidates, select
from backend.smart import focus_scores
from backend.studio import Studio
from tests import test_media
from tests.test_film import music_file


class ColorFocusModel:
    version = ("fixture", 1)
    calls = 0

    def __init__(self, _options):
        pass

    def infer(self, image):
        type(self).calls += 1
        red, green, blue = np.asarray(image, dtype=float).mean(axis=(0, 1))
        scores = dict.fromkeys(FOCUS_LABELS, 0.)
        if green > max(red, blue):
            scores.update(animal=.95, landscape=.78)
        elif red > max(green, blue):
            scores["human"] = .90
        else:
            scores["food"] = .80
        return scores


class FocusTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp

    def test_normalization_and_multilabel_score(self):
        self.assertEqual(sampling_focus(), {"mode": "auto", "labels": [], "strength": 70})
        self.assertEqual(sampling_focus({"mode": "auto", "labels": ["human"]})["labels"], [])
        self.assertEqual(sampling_focus({"mode": "custom", "labels": []})["mode"], "auto")
        self.assertEqual(sampling_focus({"mode": "custom", "labels": ["human", "landscape", "human"]})["labels"],
                         ["landscape", "human"])
        for value in ({"mode": "invalid"}, {"mode": "custom", "labels": ["invented"]}, {"mode": "auto", "strength": 110}):
            with self.assertRaises(ValueError):
                sampling_focus(value)
        text = np.tile([0., 1.], (18, 1))
        text[0] = text[3] = [1., 0.]
        scores = focus_scores(np.array([[1., 0.]]), text)
        self.assertEqual((scores["landscape"], scores["human"], scores["animal"]), (1., 1., 0.))
        self.assertGreater(sum(scores.values()), 1.)

    def test_selection_strength_balance_quality_and_pin_exclude(self):
        def row(number, quality, labels):
            return {"id": f"{number:012x}", "kind": "image", "capture": None, "day": None, "event": "trip",
                    "path": str(number), "analysis": {"quality": quality, "hash": f"{number * 0x1a2b3c4d5e6f07:016x}"},
                    "focus_scores": labels}
        base = row(1, .8, {})
        scenery = row(2, .76, {"landscape": .4})
        people = row(3, .62, {"human": .93})
        animals = row(4, .61, {"animal": .95})
        pool = [base, scenery, people, animals]
        focus = sampling_focus({"mode": "custom", "labels": ["landscape", "human", "animal"], "strength": 100})
        self.assertEqual([select(pool, 1, focus={**focus, "strength": strength})[0]["id"]
                          for strength in (0, 50, 100)], [base["id"], scenery["id"], people["id"]])
        for label, preferred in (("landscape", scenery), ("human", people), ("animal", animals)):
            self.assertIn(preferred, select(pool, 1, focus={**focus, "labels": [label]}))
        self.assertEqual(focus_boost({"human": 1., "landscape": 1., "animal": 1.}, focus),
                         focus_boost({"human": 1.}, focus))
        other_people = row(5, .62, {"human": .92})
        balanced = select([people, other_people, animals], 2, focus=focus)
        self.assertIn(animals, balanced)
        self.assertEqual(select(pool, 1, preferences={"pinned": [base["id"], people["id"]],
                                                      "excluded": [people["id"]]}, focus=focus), [base])
        self.assertEqual(select(pool, 2), select(pool, 2, focus={**focus, "strength": 0}))
        dark = row(6, .05, {})
        dark.update(focus_samples=[{"frame_ms": 0, "scores": {"animal": 1.}}])
        self.assertEqual(focus_candidates([dark], focus)[0]["focus_scores"], {})

    def fixture(self):
        project = self.store.project(name="V9 test", folders=[self.source])
        day = "2026-09-01"
        for name, color in (("locked", "blue"), ("food", "blue"), ("human", "red"), ("outside", "green"),
                            ("excluded", "green")):
            photo = Image.new("RGB", (192, 108), color)
            drawing = ImageDraw.Draw(photo)
            for offset in range(0, 185, 16):
                drawing.ellipse((offset, 8, offset + 7, 96), fill="white")
            photo.save(self.source / (name + ".jpg"))
        video = self.source / "sequence.mp4"
        command([executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                 "color=red:s=192x108:r=25:d=3,drawgrid=w=14:h=16:t=2:c=white", "-f", "lavfi", "-i",
                 "color=lime:s=192x108:r=25:d=3,drawgrid=w=18:h=20:t=2:c=white", "-filter_complex",
                 "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", "-threads", "1", str(video)])
        studio = Studio(self.store)
        scan(self.store, project["id"])
        rows = {Path(row["path"]).stem: row for row in studio.available(project["id"])}
        for name, row in rows.items():
            correction(self.store, project["id"], row["id"], ("2026-09-02" if name == "outside" else day) + "T10:00")
        track = music_file(self.store.data / "track.wav", 6)
        music = {**audio_info(track), "start_ms": 300, "end_ms": 4300}
        settings = {"sampling_date_range": {"enabled": True, "start": day, "end": day},
                    "sampling_focus": {"mode": "custom", "labels": ["animal"], "strength": 100},
                    "preferences": {"pinned": [rows["food"]["id"]], "excluded": [rows["excluded"]["id"]]}}
        self.store.project(project["id"], settings=settings)
        self.rows, self.settings, self.music, self.studio, self.project = rows, settings, music, studio, project
        paths = [Path(row["path"]) for row in rows.values()]
        self.before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}

    def test_job_temporal_focus_persistence_cache_and_resample(self):
        self.fixture()
        ColorFocusModel.calls = 0
        project, studio, rows = self.project["id"], self.studio, self.rows
        options = {"music": self.music, "style": "Dynamic", "shot_plan": {"mode": "exact", "target": 2}}
        report = lambda *_: None
        with patch("backend.studio.enhance", side_effect=lambda _store, items, *_: (items, [])), \
             patch("backend.smart.FocusModel", ColorFocusModel):
            with self.assertRaisesRegex(ValueError, "requires Smart Mode"):
                studio.task(project, "film", {**options, "mode": "fast"}, report)
            self.assertEqual(ColorFocusModel.calls, 0)
            options["mode"] = "smart"
            result = studio.task(project, "film", options, report)
            self.assertEqual(result["focus_analysis"], {"eligible": 4, "cached": 0, "classified": 4})
            edit = result["edit"]
            self.assertEqual({clip["media_id"] for clip in edit["clips"]}, {rows["food"]["id"], rows["sequence"]["id"]})
            shot = next(clip for clip in edit["clips"] if clip["kind"] == "video")
            self.assertGreater(shot["source_out_ms"], 3000)
            self.assertLess(shot["source_in_ms"], rows["sequence"]["duration_ms"])
            self.assertEqual(edit["duration_ms"], 4000)
            self.assertTrue(any("no strong match" in warning for warning in result["warnings"]))

            locked = next(clip for clip in edit["clips"] if clip["kind"] == "image")
            locked.update(locked=True, rotation_degrees=90, title="Manually protected")
            studio.save(project, edit)
            snapshot = copy.deepcopy(edit)
            calls = ColorFocusModel.calls
            result = studio.task(project, "film", {**options, "resample": True}, report)
            self.assertLess(result["focus_analysis"]["eligible"], 4)
            self.assertEqual(result["focus_analysis"]["classified"], 0)
            self.assertEqual(ColorFocusModel.calls, calls)
            self.assertEqual(next(clip for clip in result["edit"]["clips"] if clip["locked"]), locked)
            self.assertEqual([(c["timeline_ms"], c["duration_ms"]) for c in result["edit"]["clips"]],
                             [(c["timeline_ms"], c["duration_ms"]) for c in snapshot["clips"]])

            with self.store.db() as db:
                self.assertEqual({row["media"] for row in db.execute("SELECT media FROM analysis WHERE module='fast'")},
                                 {rows[key]["id"] for key in ["food", "locked", "human", "sequence"]})
                db.execute("UPDATE analysis SET result='bad json' WHERE media=? AND module='film-focus'", (rows["sequence"]["id"],))
            recovered = studio.task(project, "film", {**options, "resample": True}, report)
            self.assertEqual(recovered["focus_analysis"]["classified"], 1)
            with patch.object(ColorFocusModel, "version", ("fixture", 2)):
                changed = studio.task(project, "film", {**options, "resample": True}, report)
            self.assertEqual(changed["focus_analysis"]["classified"], changed["focus_analysis"]["eligible"])

        saved = studio.load(project, "travel")
        path = self.store.output / "Focus.travel.json"
        studio.save(project, saved, path)
        imported, imported_edit = studio.import_edit(path)
        self.assertEqual(imported["settings"]["sampling_focus"], self.settings["sampling_focus"])
        self.assertEqual(imported_edit["sampling_focus"], self.settings["sampling_focus"])
        self.assertEqual(preview_plan(saved)[0], preview_plan({**saved, "sampling_focus": sampling_focus()})[0])
        with patch("backend.smart.FocusModel", side_effect=ValueError("Missing local model")):
            with self.assertRaisesRegex(ValueError, "Missing local model"):
                studio.task(project, "film", options, report)
        self.assertEqual(studio.load(project, "travel"), saved)
        self.assertTrue(all(before == (path.read_bytes(), path.stat().st_mtime_ns) for path, before in self.before.items()))

    def test_auto_uses_existing_fast_and_smart_paths(self):
        self.fixture()
        studio, project = self.studio, self.project["id"]
        options = {"music": self.music, "style": "Dynamic", "shot_plan": {"mode": "approximate", "target": 20}}
        self.store.project(project, settings={"sampling_focus": sampling_focus()})
        with patch("backend.studio.classify_focus", side_effect=AssertionError("Auto bypasses CLIP")), \
             patch("backend.studio.enhance", side_effect=lambda _store, items, *_: (items, [])) as enhanced:
            fast = studio.task(project, "film", {**options, "mode": "fast"}, lambda *_: None)["edit"]
            enhanced.assert_not_called()
            smart = studio.task(project, "film", {**options, "mode": "smart"}, lambda *_: None)["edit"]
            enhanced.assert_called_once()
        strip = lambda edit: [(clip["media_id"], clip["duration_ms"], clip["source_in_ms"]) for clip in edit["clips"]]
        self.assertEqual(strip(fast), strip(smart))
        state = self.store.project(project)
        items, warnings = analyze_library(self.store, [row for row in studio.available(project) if row["day"] == "2026-09-01"])
        self.assertEqual(warnings, [])
        legacy = generate_film(state, items, self.music, "Dynamic", plan=options["shot_plan"])
        self.assertEqual(strip(fast), strip(legacy))
        validate_film(smart)

