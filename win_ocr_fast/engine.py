"""
Persistent warm Windows 10/11 WinRT `Windows.Media.Ocr.OcrEngine` worker.
Avoids cold PowerShell/COM startup on every call so repeated OCR queries finish in ~8-25ms.
Author: Aniket Kumar Gupta (Annyy). License: MIT.
"""

from __future__ import annotations

import atexit
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional, Union

from PIL import Image

_PS_WORKER = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($op, $resultType) {
    $m = $asTaskGeneric.MakeGenericMethod($resultType)
    $t = $m.Invoke($null, @($op))
    $t.Wait() | Out-Null
    return $t.Result
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {
    $langs = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
    if ($langs.Count -gt 0) {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langs[0])
    }
}
[Console]::Out.WriteLine('{"ready":' + ($null -ne $engine).ToString().ToLower() + '}')
[Console]::Out.Flush()

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $line = $line.Trim()
    if (-not $line) { continue }
    if ($line -eq '__QUIT__') { break }
    try {
        $req = $line | ConvertFrom-Json
        $imgPath = [string]$req.path
        if ($null -eq $engine -or -not (Test-Path -LiteralPath $imgPath)) {
            [Console]::Out.WriteLine('{"ok":false,"items":[]}')
            [Console]::Out.Flush()
            continue
        }
        $sf = Await-WinRT ([Windows.Storage.StorageFile]::GetFileFromPathAsync($imgPath)) ([Windows.Storage.StorageFile])
        $stream = Await-WinRT ($sf.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $dec = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bmp = Await-WinRT ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await-WinRT ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
        $items = New-Object System.Collections.ArrayList
        foreach ($ln in $res.Lines) {
            $minX = 999999.0; $minY = 999999.0; $maxX = 0.0; $maxY = 0.0
            foreach ($wd in $ln.Words) {
                $r = $wd.BoundingRect
                $wx1 = [int][Math]::Round($r.X)
                $wy1 = [int][Math]::Round($r.Y)
                $wx2 = [int][Math]::Round($r.X + $r.Width)
                $wy2 = [int][Math]::Round($r.Y + $r.Height)
                if ($r.X -lt $minX) { $minX = $r.X }
                if ($r.Y -lt $minY) { $minY = $r.Y }
                if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
                if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
                [void]$items.Add(@{ text = [string]$wd.Text; rect = @($wx1, $wy1, $wx2, $wy2); kind = 'word' })
            }
            if ($maxX -gt $minX) {
                [void]$items.Add(@{
                    text = [string]$ln.Text
                    rect = @([int][Math]::Round($minX), [int][Math]::Round($minY), [int][Math]::Round($maxX), [int][Math]::Round($maxY))
                    kind = 'line'
                })
            }
        }
        $stream.Dispose()
        $outJson = (@{ ok = $true; items = $items } | ConvertTo-Json -Depth 4 -Compress)
        [Console]::Out.WriteLine($outJson)
        [Console]::Out.Flush()
    } catch {
        [Console]::Out.WriteLine('{"ok":false,"items":[]}')
        [Console]::Out.Flush()
    }
}
"""


@dataclass(frozen=True)
class OcrBox:
    """Detected text region in image pixel coordinates."""

    text: str
    rect: tuple[int, int, int, int]  # (x1, y1, x2, y2)
    kind: str = "word"  # "word" | "line"
    score: float = 1.0

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.rect
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    @property
    def width(self) -> int:
        return max(0, self.rect[2] - self.rect[0])

    @property
    def height(self) -> int:
        return max(0, self.rect[3] - self.rect[1])


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]+", " ", (text or "").lower())).strip()


class WinOcrEngine:
    """Thread-safe warm Windows WinRT OCR worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._script_path: Optional[Path] = None
        self._ready = False

    def __enter__(self) -> "WinOcrEngine":
        self.warm()
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.close()

    def warm(self) -> bool:
        """Start the hidden WinRT OCR worker ahead of time so subsequent queries stay sub-15ms."""
        with self._lock:
            return self._ensure_started()

    def _ensure_started(self) -> bool:
        if sys.platform != "win32":
            raise RuntimeError("win-ocr-fast requires Windows 10/11 (Windows.Media.Ocr).")
        if self._proc is not None and self._proc.poll() is None and self._ready:
            return True
        self._stop_locked()
        tmp_dir = Path(tempfile.gettempdir()) / "win_ocr_fast"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        sp = tmp_dir / f"worker_{os.getpid()}_{id(self)}.ps1"
        sp.write_text(_PS_WORKER, encoding="utf-8")
        self._script_path = sp
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(sp)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
            bufsize=1,
        )
        self._proc = proc
        ready_line = proc.stdout.readline() if proc.stdout else ""
        data = json.loads(ready_line) if ready_line.strip().startswith("{") else {}
        self._ready = bool(data.get("ready"))
        if not self._ready:
            self._stop_locked()
        return self._ready

    def recognize_file(self, image_path: Union[str, Path]) -> list[OcrBox]:
        """Run OCR on an existing image file (PNG, JPEG, BMP) and return word & line OcrBoxes."""
        path = Path(image_path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"Image not found: {path}")
        with self._lock:
            if not self._ensure_started():
                return []
            proc = self._proc
            if proc is None or proc.stdin is None or proc.stdout is None:
                return []
            try:
                proc.stdin.write(json.dumps({"path": str(path)}) + "\n")
                proc.stdin.flush()
                raw = proc.stdout.readline()
                if not raw:
                    self._stop_locked()
                    return []
                payload = json.loads(raw)
                if not payload.get("ok"):
                    return []
                boxes: list[OcrBox] = []
                for it in payload.get("items") or []:
                    rect = it.get("rect") or []
                    txt = str(it.get("text") or "").strip()
                    if txt and len(rect) == 4:
                        boxes.append(
                            OcrBox(
                                text=txt,
                                rect=(int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])),
                                kind=str(it.get("kind") or "word"),
                            )
                        )
                return boxes
            except Exception:
                self._stop_locked()
                return []

    def recognize_image(self, image: Image.Image) -> list[OcrBox]:
        """Run OCR on an in-memory PIL.Image."""
        tmp_dir = Path(tempfile.gettempdir()) / "win_ocr_fast"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_png = tmp_dir / f"img_{os.getpid()}_{threading.get_ident()}_{time.time_ns()}.png"
        try:
            image.convert("RGB").save(str(tmp_png), format="PNG", compress_level=1)
            return self.recognize_file(tmp_png)
        finally:
            try:
                tmp_png.unlink(missing_ok=True)
            except Exception:
                pass

    def extract_text(self, source: Union[str, Path, Image.Image]) -> str:
        """Return newline-joined recognized text lines from a file path or PIL.Image."""
        boxes = self.recognize_image(source) if isinstance(source, Image.Image) else self.recognize_file(source)
        return "\n".join(b.text for b in boxes if b.kind == "line")

    def find_text(
        self,
        source: Union[str, Path, Image.Image],
        query: str,
        min_score: float = 0.72,
    ) -> Optional[OcrBox]:
        """Locate the best matching word/line OcrBox for `query` (exact -> substring -> fuzzy)."""
        q = _normalize(query)
        if not q:
            return None
        boxes = self.recognize_image(source) if isinstance(source, Image.Image) else self.recognize_file(source)
        q_toks = q.split()
        best_score = 0.0
        best_box: Optional[OcrBox] = None

        for b in boxes:
            cand = _normalize(b.text)
            if not cand:
                continue
            score = 0.0
            if cand == q:
                score = 1.0 if b.kind == "word" or len(q_toks) > 1 else 0.96
            elif len(q_toks) == 1 and q in cand.split():
                score = 0.90 if b.kind == "word" else 0.82
            elif q in cand:
                score = 0.72 + 0.22 * (len(q) / max(1, len(cand)))
            else:
                c_toks = set(cand.split())
                if len(q_toks) > 1 and all(t in c_toks for t in q_toks):
                    score = 0.86
                else:
                    ratio = SequenceMatcher(None, q, cand).ratio()
                    if ratio >= 0.78:
                        score = ratio * 0.84
            if score > best_score:
                best_score = score
                best_box = OcrBox(text=b.text, rect=b.rect, kind=b.kind, score=round(score, 3))

        return best_box if best_box and best_score >= min_score else None

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._ready = False
        if proc is not None:
            if proc.poll() is None:
                try:
                    if proc.stdin:
                        proc.stdin.write("__QUIT__\n")
                        proc.stdin.flush()
                    proc.wait(timeout=0.5)
                except Exception:
                    try:
                        proc.terminate()
                        proc.wait(timeout=0.5)
                    except Exception:
                        pass
            for pipe in (proc.stdin, proc.stdout):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
        if self._script_path is not None:
            try:
                self._script_path.unlink(missing_ok=True)
            except Exception:
                pass
            self._script_path = None

    def close(self) -> None:
        with self._lock:
            self._stop_locked()


_DEFAULT_ENGINE = WinOcrEngine()
atexit.register(_DEFAULT_ENGINE.close)


def ocr_file(image_path: Union[str, Path]) -> list[OcrBox]:
    return _DEFAULT_ENGINE.recognize_file(image_path)


def ocr_image(image: Image.Image) -> list[OcrBox]:
    return _DEFAULT_ENGINE.recognize_image(image)


def ocr_text(source: Union[str, Path, Image.Image]) -> str:
    return _DEFAULT_ENGINE.extract_text(source)


def find_text(source: Union[str, Path, Image.Image], query: str, min_score: float = 0.72) -> Optional[OcrBox]:
    return _DEFAULT_ENGINE.find_text(source, query, min_score=min_score)


def shutdown() -> None:
    _DEFAULT_ENGINE.close()
