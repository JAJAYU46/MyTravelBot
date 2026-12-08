import unittest
from unittest.mock import patch

from backend.film import generate_film, validate_film
from backend.studio import Studio
from tests import test_media


class ShotTargetTests(unittest.TestCase):
    def setUp(self):
        self.project = {"id": "trip", "settings": {}, "folders": []}
        self.items = [{"id": f"{index:024x}", "path": f"photo-{index:03}.jpg", "kind": "image",
                       "day": f"2026-02-{index // 8 + 1:02}", "event": "Trip",
                       "capture": {"value": f"2026-02-{index // 8 + 1:02}T{index % 8:02}:00:00", "utc": None},
                       "analysis": {"quality": .9, "hash": hex(index)}} for index in range(210)]
        self.music = {"path": "track.wav", "length_ms": 91392, "start_ms": 0, "end_ms": 91392}
        self.features = {"beats": list(range(520, 91392, 520)), "energy": [.1, .4, .2, .6], "tempo": 115}

    def generate(self, plan=None, previous=None):
        with patch("backend.film.music_features", return_value=self.features):
            return validate_film(generate_film(self.project, self.items, self.music, "Dynamic", previous=previous, plan=plan))

    def test_exact_counts_and_legacy_auto(self):
        self.assertEqual(len(self.generate()["clips"]), round(91392 / 2200))
        for target in (20, 65, 200):
            result = self.generate({"mode": "exact", "target": target})
            self.assertEqual(len(result["clips"]), target)
            self.assertEqual(sum(clip["duration_ms"] for clip in result["clips"]), 91392)
            self.assertEqual([clip["path"] for clip in result["clips"]], sorted(clip["path"] for clip in result["clips"]))
            self.assertTrue(any(clip["timeline_ms"] in self.features["beats"] for clip in result["clips"]))

    def test_auto_generate_honors_current_pins_over_previous_timeline_removals(self):
        project_store = test_media.MediaTests()
        project_store.setUp()
        self.addCleanup(project_store.doCleanups)
        store = project_store.store
        studio = Studio(store)
        project = store.project()["id"]
        plan = {"mode": "exact", "target": 13}
        previous = self.generate(plan)
        pinned = [item["id"] for item in self.items[:13]]
        previous["omitted_media_ids"] = [*pinned[5:], self.items[13]["id"]]
        studio.save(project, previous)
        store.project(project, settings={"preferences": {"pinned": pinned, "excluded": []}})
        options = {"music": self.music, "style": "Dynamic", "mode": "fast", "shot_plan": plan}
        with patch.object(studio, "available", return_value=self.items), \
             patch.object(studio, "analyzed", return_value=(self.items, [])), \
             patch("backend.film.music_features", return_value=self.features):
            resampled = studio.task(project, "film", {**options, "resample": True}, lambda *_: None)["edit"]
            self.assertTrue(set(pinned[5:]).isdisjoint(clip["media_id"] for clip in resampled["clips"]))
            fresh = studio.task(project, "film", options, lambda *_: None)["edit"]
        self.assertEqual([clip["media_id"] for clip in fresh["clips"]], pinned)
        self.assertEqual(fresh["omitted_media_ids"], [self.items[13]["id"]])
        self.assertEqual(fresh["duration_ms"], self.music["length_ms"])

    def test_approximate_and_locked_feasibility(self):
        for target in (20, 50, 100, 150, 200):
            plan = {"mode": "approximate", "target": target}
            self.assertTrue(round(target * .88) <= len(self.generate(plan)["clips"]) <= round(target * 1.12))
        previous = self.generate({"mode": "exact", "target": 20})
        previous["clips"][1].update(locked=True, rotation_degrees=90)
        result = self.generate({"mode": "exact", "target": 50}, previous)
        found = next(shot for shot in result["clips"] if shot["id"] == previous["clips"][1]["id"])
        self.assertEqual((found["rotation_degrees"], found["duration_ms"]), (90, previous["clips"][1]["duration_ms"]))
        self.items = self.items[:3]
        with self.assertRaisesRegex(ValueError, "Try 3 shots"):
            self.generate({"mode": "exact", "target": 65})
