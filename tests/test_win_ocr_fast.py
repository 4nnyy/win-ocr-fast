"""Unit tests for win-ocr-fast."""

from __future__ import annotations

import sys
import unittest
from PIL import Image, ImageDraw, ImageFont

from win_ocr_fast import WinOcrEngine


def _render_ui_fixture() -> Image.Image:
    img = Image.new("RGB", (800, 320), (255, 255, 255))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 30)
    except Exception:
        font = ImageFont.load_default()
    d.text((40, 40), "Export Report", fill=(10, 10, 10), font=font)
    d.text((40, 120), "Connection Timeout 504", fill=(10, 10, 10), font=font)
    d.text((40, 210), "Save Changes", fill=(10, 10, 10), font=font)
    return img


@unittest.skipUnless(sys.platform == "win32", "Windows-only WinRT OCR")
class TestWinOcrFast(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = WinOcrEngine()
        cls.engine.warm()
        cls.img = _render_ui_fixture()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.close()

    def test_extract_text(self) -> None:
        txt = self.engine.extract_text(self.img)
        self.assertIn("Export Report", txt)
        self.assertIn("Save Changes", txt)

    def test_find_text_exact_and_bounds(self) -> None:
        box = self.engine.find_text(self.img, "Save Changes")
        self.assertIsNotNone(box)
        assert box is not None
        self.assertGreaterEqual(box.score, 0.9)
        cx, cy = box.center
        self.assertTrue(40 <= cx <= 340)
        self.assertTrue(190 <= cy <= 270)

    def test_find_text_fuzzy(self) -> None:
        box = self.engine.find_text(self.img, "Export Reprt")
        self.assertIsNotNone(box)
        assert box is not None
        self.assertIn("Export", box.text)

    def test_blank_image_returns_empty(self) -> None:
        blank = Image.new("RGB", (200, 120), (255, 255, 255))
        self.assertEqual(self.engine.extract_text(blank), "")
        self.assertIsNone(self.engine.find_text(blank, "Missing"))


if __name__ == "__main__":
    unittest.main()
