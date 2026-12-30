"""Benchmark cold vs warm WinRT OCR latency on Windows 10/11."""

from __future__ import annotations

import statistics
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from win_ocr_fast import WinOcrEngine


def make_sample_image(path: Path) -> None:
    img = Image.new("RGB", (960, 420), (248, 248, 250))
    draw = ImageDraw.Draw(img)
    try:
        title_font = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 34)
        body_font = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 24)
    except Exception:
        title_font = body_font = ImageFont.load_default()

    draw.text((40, 36), "Deploy Production Build", fill=(16, 16, 20), font=title_font)
    draw.text((40, 108), "Status: All 241 checks passed on Windows x64", fill=(36, 36, 44), font=body_font)
    draw.text((40, 160), "Latency target: under 15 ms per warm frame", fill=(36, 36, 44), font=body_font)
    draw.rounded_rectangle([40, 240, 290, 304], radius=10, fill=(20, 20, 24))
    draw.text((76, 256), "Confirm Release", fill=(250, 250, 252), font=body_font)
    img.save(str(path), format="PNG")


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        sample = Path(td) / "bench.png"
        make_sample_image(sample)
        with WinOcrEngine() as engine:
            t0 = time.perf_counter()
            first = engine.recognize_file(sample)
            first_ms = (time.perf_counter() - t0) * 1000.0

            warm_runs = []
            for _ in range(10):
                t1 = time.perf_counter()
                engine.recognize_file(sample)
                warm_runs.append((time.perf_counter() - t1) * 1000.0)

            hit = engine.find_text(sample, "Confirm Release")
            print(f"Lines detected: {sum(1 for b in first if b.kind == 'line')}")
            print(f"First call (post-warm): {first_ms:.2f} ms")
            print(f"Warm median (10 runs):  {statistics.median(warm_runs):.2f} ms")
            print(f"Warm min / max:         {min(warm_runs):.2f} ms / {max(warm_runs):.2f} ms")
            if hit:
                print(f"find_text('Confirm Release'): center={hit.center} rect={hit.rect} score={hit.score}")


if __name__ == "__main__":
    main()
