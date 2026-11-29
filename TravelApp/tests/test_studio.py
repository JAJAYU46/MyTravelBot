import json
import threading
import time
import unittest

from backend.book import new_page
from backend.jobs import Jobs
from backend.media import media_rows, scan
from backend.studio import Studio
from tests import test_media


class StudioTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp
    image = test_media.MediaTests.image

    def test_duplicate_relink_and_save_as(self):
        old_root = self.source / "old"
        old = self.image(old_root / "photo.JPG")
        studio = Studio(self.store)
        project = self.store.project(name="Old", folders=[old_root])
        scan(self.store, project["id"])
        item = media_rows(self.store, project["id"])[0]
        page = new_page("cover", "Original", [{
            "media_id": item["id"], "path": item["path"], "kind": "image", "frame_ms": 0,
            "fit": "crop", "crop_x": .5, "crop_y": .5,
        }])
        original = {"kind": "book", "schema_version": 1, "book_id": "ident", "folders": project["folders"],
                    "settings": {"title": "Original", "size": "A5", "orientation": "portrait"}, "pages": [page]}
        saved = self.store.output / "saved.book.json"
        studio.save(project["id"], original, saved)
        with self.assertRaisesRegex(ValueError, "already exists"):
            studio.save(project["id"], original, saved)
        with self.assertRaisesRegex(ValueError, "outside the source folders"):
            studio.save(project["id"], original, old_root / "other.book.json")
        copy = self.store.duplicate(project["id"], "New")
        self.assertEqual(studio.load(copy["id"], "book")["pages"], original["pages"])
        self.assertNotEqual(studio.load(copy["id"], "book")["book_id"], original["book_id"])
        replacement = self.source / "new"
        old_root.rename(replacement)
        self.assertEqual(studio.missing(project["id"]), [str(old)])
        self.assertEqual(studio.relink(project["id"], old_root, replacement), {"relinked": 1})
        self.assertFalse(studio.missing(project["id"]))
        resolved = studio.load(project["id"], "book")["pages"][0]["photos"][0]
        self.assertEqual(resolved["path"], str(replacement / old.name))
        self.assertNotEqual(resolved["media_id"], item["id"])
        self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["pages"], original["pages"])
        self.assertTrue(studio.missing(copy["id"]))

    def test_job_cancellation_retains_log_and_can_retry(self):
        started = threading.Event()
        release = threading.Event()
        def operation(project, action, options, report):
            report(0, 1, "Working on source")
            started.set()
            release.wait(timeout=3)
            report(0, 1)
            return {"done": True}

        jobs = Jobs(self.store, operation)
        self.addCleanup(jobs.executor.shutdown)
        project = self.store.project()["id"]
        job = jobs.start(project, "analyze", {})
        self.assertTrue(started.wait(timeout=3))
        jobs.cancel(job["id"])
        release.set()
        for _ in range(100):
            state = jobs.get(job["id"])
            if state["status"] == "cancelled":
                break
            time.sleep(.02)
        self.assertEqual(state["status"], "cancelled")
        self.assertEqual(state["logs"], ["Working on source"])
        again = jobs.start(project, job["action"], job["options"])
        jobs.executor.shutdown()
        self.assertEqual(jobs.get(again["id"])["result"], {"done": True})
