import unittest

from pypdf import PdfReader
from pptx import Presentation

from backend.book import export_book, generate_book, layout
from backend.media import media_rows, scan
from backend.sampling import analyze_library
from backend.studio import Studio
from tests import test_media


class BookTests(unittest.TestCase):
    setUp = test_media.MediaTests.setUp
    image = test_media.MediaTests.image

    def test_book_only_and_editable_exports(self):
        for index in range(3):
            self.image(self.source / str(index) / f"{index}.jpg", f"2025:11:{20 + index} 10:10:10")
        project = self.store.project(name="Europe", folders=[self.source])
        scan(self.store, project["id"])
        items, _ = analyze_library(self.store, media_rows(self.store, project["id"]))
        settings = {"title": "Europe", "pages": 6, "density": 2, "size": "A5", "font": "serif",
                    "orientation": "landscape", "theme": "Alpine", "grouping": "date", "captions": True}
        book = generate_book(project, items, settings)
        self.assertEqual(len(book["pages"]), 5)
        page = book["pages"][1]
        page["title"] = "Edited page"
        page["caption"] = "A very long caption " * 85
        book["pages"][1:3] = reversed(book["pages"][1:3])
        studio = Studio(self.store)
        studio.save(project["id"], book)
        self.assertEqual(studio.load(project["id"], "book"), book)
        w, h = book["size_mm"]
        for x, y, width, height in layout(w, h, page)["photos"]:
            self.assertTrue(0 <= x < x + width <= w and 0 <= y < y + height <= h)
        pdf = export_book(book, "pdf", self.store.output / "book.pdf")
        pptx = export_book(book, "pptx", self.store.output / "book.pptx")
        pdf_document, ppt_document = PdfReader(pdf), Presentation(pptx)
        self.assertEqual(len(pdf_document.pages), len(ppt_document.slides))
        self.assertAlmostEqual(float(pdf_document.pages[0].mediabox.width), w * 72 / 25.4, places=3)
        self.assertIn("Edited page", pdf_document.pages[2].extract_text())
        shapes = ppt_document.slides[2].shapes
        self.assertTrue(any(shape.has_text_frame and shape.text == "Edited page" for shape in shapes))
        self.assertEqual(len([shape for shape in shapes if shape.shape_type == 13]), 1)
        self.assertIsNone(studio.load(project["id"], "travel"))
