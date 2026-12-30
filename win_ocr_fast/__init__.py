"""
win-ocr-fast — Sub-10ms warm native Windows WinRT OCR for Python.
Zero model downloads, zero GPU required, word + line pixel bounding boxes.
Author: Aniket Kumar Gupta (Annyy). License: MIT.
"""

from .engine import (
    OcrBox,
    WinOcrEngine,
    find_text,
    ocr_file,
    ocr_image,
    ocr_text,
    shutdown,
)

__all__ = [
    "OcrBox",
    "WinOcrEngine",
    "find_text",
    "ocr_file",
    "ocr_image",
    "ocr_text",
    "shutdown",
]
__version__ = "0.1.0"
