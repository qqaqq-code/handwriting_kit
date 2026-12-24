"""Integration tests use generated pages and never read a user's job."""

import tempfile
import unittest
from pathlib import Path

import pymupdf as pdf

from handwriting import convert, demo, init, preflight, read_json, save_json


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_demo_and_single_character(self):
        demo(self.root)
        job = self.root / "run" / "job.json"
        report = read_json(job.with_name("report.json"))
        self.assertEqual(report["coverage_percent"], 80)
        self.assertEqual(report["from_font"], 6)
        self.assertTrue(report["text_checked"])

        config = read_json(job)
        config["photos"][0]["lines"] = [
            {"box": [68, 28, 151, 112], "text": "山", "skip": []}
        ]
        save_json(job, config)
        report = convert(job)
        self.assertEqual(report["samples"], 1)
        self.assertEqual(report["from_photos"], 2)
        self.assertFalse(report["fit_enabled"])
        self.assertEqual(report["from_photos"] + report["from_font"], report["han"])

        config["photos"][0]["lines"][0]["skip"] = [1]
        save_json(job, config)
        with self.assertRaisesRegex(ValueError, "没有共同汉字"):
            convert(job)

    def test_preserve_existing_job(self):
        sentinel = self.root / "job.json"
        sentinel.write_text("existing", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "空目录"):
            init("unused.pdf", [], self.root)
        self.assertEqual(sentinel.read_text(encoding="utf8"), "existing")

    def test_empty_page(self):
        source = self.root / "blank.pdf"
        with pdf.open() as doc:
            doc.new_page()
            doc.save(source)
        with self.assertRaisesRegex(ValueError, "没有文字层"):
            preflight(source)


if __name__ == "__main__":
    unittest.main()
