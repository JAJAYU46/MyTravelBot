import unittest
from backend.sampling import analyze, select
from tests import test_media
from backend.media import media_rows, scan


class SamplingTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp
    image = test_media.MediaTests.image

    def test_duplicate_diversity_and_manual_preferences(self):
        for folder, name in (("A", "1.JPG"), ("A", "2.JPG"), ("B", "3.JPG")):
            self.image(self.source / folder / name)
        project = self.store.project(folders=[self.source])["id"]
        scan(self.store, project)
        rows = media_rows(self.store, project)
        items = [{**row, "analysis": analyze(self.store, row)} for row in rows]
        self.assertEqual(analyze(self.store, rows[0]), items[0]["analysis"])
        self.assertEqual({item["event"] for item in select(items, 3, "book")}, {"A", "B"})
        self.assertEqual(len(select(items, 3, "book")), 2)
        preferences = {"pinned": [items[1]["id"]], "excluded": [items[0]["id"]]}
        self.assertEqual({item["id"] for item in select(items, 2, "film", preferences, 10)},
                         {items[1]["id"], items[2]["id"]})

    def test_short_selection_spans_the_trip(self):
        for day in range(1, 9):
            self.image(self.source / f"day-{day}.JPG", f"2025:11:{day:02} 10:00:00")
        project = self.store.project(folders=[self.source])["id"]
        scan(self.store, project)
        items = [{**row, "analysis": analyze(self.store, row)} for row in media_rows(self.store, project)]
        selected = select(items, 3, "film")
        self.assertEqual([item["day"] for item in selected], ["2025-11-01", "2025-11-05", "2025-11-08"])
