import unittest
from unittest.mock import patch

from backend.film import change_audio, generate_film, validate_film
from backend.studio import Studio
from tests import test_media
from tests.test_film import music_file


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

    def test_change_audio_preserves_shots_and_snaps_existing_cuts(self):
        previous = self.generate({"mode": "exact", "target": 3})
        previous["clips"][0].update(locked=True, rotation_degrees=90, title="Locked edit")
        previous["clips"][1]["motion"] = True
        for clip, duration, start in zip(previous["clips"], (300, 700, 1000), (0, 300, 1000)):
            clip.update(duration_ms=duration, timeline_ms=start)
        previous["duration_ms"] = 2000
        music = {"path": "new.wav", "start_ms": 500, "end_ms": 2500, "length_ms": 5000}
        features = {"beats": [260, 360, 980, 1200], "energy": [], "tempo": 120}
        with patch("backend.film.audio_info", return_value={"path": music["path"], "length_ms": 5000}), \
             patch("backend.film.music_features", return_value=features) as analyze:
            changed = validate_film(change_audio(previous, music))
            analyze.assert_called_once_with("new.wav", 500, 2500)
            self.assertEqual([clip["timeline_ms"] for clip in changed["clips"]], [0, 260, 980])
            untimed = change_audio({**previous, "snap": False}, {**music, "end_ms": 3500})
            self.assertEqual([clip["duration_ms"] for clip in untimed["clips"]], [450, 1050, 1500])
        for old, new in zip(previous["clips"], changed["clips"]):
            keys = old.keys() - {"timeline_ms", "duration_ms"}
            self.assertEqual({key: old[key] for key in keys}, {key: new[key] for key in keys})
        self.assertEqual(changed["audio_analysis"], features)
        self.assertEqual(changed["music"], music)
        self.assertEqual(previous["clips"][1]["timeline_ms"], 300)

    def test_change_audio_job_persists_trim_and_rejects_insufficient_time(self):
        fixture = test_media.MediaTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        store = fixture.store
        studio = Studio(store)
        project = store.project()["id"]
        previous = studio.save(project, self.generate({"mode": "exact", "target": 13}))
        track = str(music_file(store.data / "replacement.wav", 4))
        music = {"path": track, "start_ms": 200, "end_ms": 3200, "length_ms": 4000}
        result = studio.task(project, "change-audio", {"music": music}, lambda *_: None)["edit"]
        self.assertEqual(result["duration_ms"], 3000)
        self.assertEqual([c["id"] for c in result["clips"]], [c["id"] for c in previous["clips"]])
        self.assertEqual(studio.load(project, "travel"), result)
        self.assertEqual(store.project(project)["settings"]["soundtrack_draft"]["path"], result["music"]["path"])
        with self.assertRaisesRegex(ValueError, "Choose a longer music trim"):
            studio.task(project, "change-audio", {"music": {**music, "end_ms": 400}}, lambda *_: None)
        self.assertEqual(studio.load(project, "travel"), result)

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
