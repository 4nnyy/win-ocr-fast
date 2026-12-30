# win-ocr-fast

Fast, zero-download native Windows 10/11 OCR for Python powered by a persistent warm WinRT `Windows.Media.Ocr.OcrEngine` worker.

Unlike Tesseract or EasyOCR, `win-ocr-fast` requires **no external binary installers, no 200 MB model weights, and no GPU**. It keeps one lightweight hidden WinRT worker process warm across calls so repeated screen/UI OCR runs in **~17–25 ms** instead of paying cold process startup every frame.

## Features

- **Zero model downloads** — uses Windows 10/11's built-in `Windows.Media.Ocr` engine directly.
- **Warm persistent worker** — eliminates per-call PowerShell/COM cold start; auto-recovers on unexpected exit.
- **Word & line bounding boxes** — returns pixel `(x1, y1, x2, y2)` rects and center coordinates for UI automation.
- **Fuzzy text locator** — `find_text(image, "Confirm Release")` ranks exact, token, substring, and fuzzy matches.
- **Thread-safe & clean shutdown** — safe as a module singleton or explicit `with WinOcrEngine() as ocr:` context manager.

## Benchmark (Windows 11 x64, 960×420 PNG, CPU only)

| Metric | Measured Result |
| --- | --- |
| External model download | **0 MB** |
| First call (post-warm) | **183.9 ms** |
| Warm median (10 runs) | **18.9 ms** |
| Warm minimum | **16.7 ms** |
| `find_text("Confirm Release")` | `center=(163, 273)`, `score=1.0` |

Run locally with:

```powershell
python examples/benchmark.py
```

## Installation

```powershell
pip install -e .
```

Requires **Windows 10/11**, **Python 3.10+**, and **Pillow**.

## Quickstart

```python
from PIL import Image
from win_ocr_fast import WinOcrEngine, find_text, ocr_text

# 1. One-line text extraction
print(ocr_text("screenshot.png"))

# 2. Locate a UI button in pixel coordinates
box = find_text("screenshot.png", "Confirm Release")
if box:
    print(f"Click at {box.center} (rect={box.rect}, score={box.score})")

# 3. Explicit lifecycle for long-running desktop agents
with WinOcrEngine() as engine:
    boxes = engine.recognize_image(Image.open("screenshot.png"))
    for b in boxes:
        if b.kind == "line":
            print(b.rect, b.text)
```

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

## License

MIT License — Created by **Aniket Kumar Gupta (Annyy)**.
