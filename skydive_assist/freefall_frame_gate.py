"""Selected-app visual change/heartbeat metadata, adapted from Freefall.

Source: https://github.com/walidboulanouar/freefall/blob/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88/src/freefall/capture/gate.py
Source blob: 6fe7d52777a4f70b1cb6e92d7aa187c17a4633c3
Adapted from Freefall fit_size, thumbnail, diff_score, moved_rect and
ChangeGate's changed-or-heartbeat flow. Unlike upstream, ONLY identical
decoded RGBA pixels may be omitted: no luminance-only equality or ignored
caret/small changes. Large captures use exact validated PNG encoding equality
only so local analysis cannot consume the Live callback budget; different
encoded bytes are always kept (not a claim that displayed pixels changed). The downsampled changed rectangle is approximate local
display metadata, full-frame if the reduced cells miss all exact pixel changes.
No image reuse for delivery or action authority, no capture, network, file
I/O or persisted images. Caller must FIRST validate the fresh selected app.

MIT License

Copyright (c) 2026 Freefall contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import math

from PIL import Image, ImageChops, ImageStat

from .desktop_broker import MAX_IMAGE_BYTES, MAX_PIXELS

THUMB = (96, 60)
CELL = 4
MAX_CELL_EDGE = 512
MAX_ANALYSIS_PIXELS = 1_500_000
HEARTBEAT_SECONDS = 2.0


@dataclass(frozen=True)
class FrameActivity:
    """Local advisory evidence only; never action or completion evidence."""
    width: int
    height: int
    changed: bool
    kept: bool
    heartbeat: bool
    changed_rect: tuple[int, int, int, int] | None
    diff_score: float | None
    observations: int
    kept_frames: int
    mode: str


@dataclass(frozen=True)
class _Baseline:
    width: int
    height: int
    png_hash: bytes
    pixel_hash: bytes | None
    thumb: bytes
    cells: bytes
    cells_size: tuple[int, int]
    last_capture: float
    last_kept: float
    observations: int
    kept_frames: int


def fit_size(width, height, max_edge):
    """Freefall fit_size: aspect preserved; never upscale."""
    if width <= 0 or height <= 0 or max_edge <= 0:
        raise ValueError("Frame dimensions and max edge must be positive.")
    long_edge = max(width, height)
    if long_edge <= max_edge:
        return width, height
    scale = max_edge / long_edge
    return max(1, round(width * scale)), max(1, round(height * scale))


def _diff_score(old_thumb, new_thumb):
    """Freefall thumbnail mean absolute difference, over all RGBA channels."""
    a = Image.frombytes("RGBA", THUMB, old_thumb)
    b = Image.frombytes("RGBA", THUMB, new_thumb)
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 4


def _moved_rect(old_cells, new_cells, cells_size, width, height):
    """Approximate changed cell bounds mapped to exact app-image pixels."""
    a = Image.frombytes("RGBA", cells_size, old_cells)
    b = Image.frombytes("RGBA", cells_size, new_cells)
    bands = ImageChops.difference(a, b).split()
    # Pillow RGBA getbbox can ignore RGB changes when alpha is unchanged.
    # Explicit union of all bands avoids losing equal-luminance colour changes.
    combined = bands[0]
    for band in bands[1:]:
        combined = ImageChops.lighter(combined, band)
    box = combined.getbbox()
    if box is None:
        # Exact pixel hash already established a difference. It may be below
        # downsampled resolution; report full-frame uncertainty, never no change.
        return (0, 0, width, height)
    cw, ch = cells_size
    l, t, r, b = box
    x0, y0 = math.floor(l * width / cw), math.floor(t * height / ch)
    x1, y1 = math.ceil(r * width / cw), math.ceil(b * height / ch)
    return x0, y0, x1 - x0, y1 - y0


def inspect_fresh(png, width, height, captured_at, baseline=None):
    """Pure two-phase change analysis. Return activity and next immutable baseline.

    The caller must validate app identity, state and fresh selected capture
    before calling. Returned baseline has bounded reduced samples and hashes
    only; never retain a full PNG, never replace a new image with an old one.
    """
    if (type(png) is not bytes or not 0 < len(png) <= MAX_IMAGE_BYTES
            or type(width) is not int or type(height) is not int
            or not 1 <= width <= 8192 or not 1 <= height <= 8192
            or width * height > MAX_PIXELS
            or type(captured_at) not in (int, float) or not math.isfinite(captured_at)
            or baseline is not None and captured_at < baseline.last_capture):
        raise ValueError("Invalid fresh selected frame.")
    png_hash = sha256(png).digest()
    same_size = baseline is not None and (width, height) == (baseline.width, baseline.height)
    mode = "exact_pixels" if width * height <= MAX_ANALYSIS_PIXELS else "exact_encoding_only"
    if mode == "exact_encoding_only":
        # The authorized native caller already verified full PNG integrity.
        # Check header geometry here too, without loading high-res pixels.
        with Image.open(BytesIO(png), formats=["PNG"]) as image:
            if image.format != "PNG" or image.size != (width, height):
                raise ValueError("Selected frame geometry mismatched.")
        changed = not same_size or png_hash != baseline.png_hash
        pixel_hash, thumb, cells, cells_size = None, b"", b"", (0, 0)
    elif same_size and png_hash == baseline.png_hash:
        # Only after a prior successful decode (and caller fresh PNG validation).
        pixel_hash = baseline.pixel_hash
        thumb, cells, cells_size = baseline.thumb, baseline.cells, baseline.cells_size
        changed = False
    else:
        with Image.open(BytesIO(png), formats=["PNG"]) as image:
            if image.format != "PNG" or image.size != (width, height):
                raise ValueError("Selected frame geometry mismatched.")
            rgba = image.convert("RGBA")
        pixel_hash = sha256(rgba.tobytes()).digest()
        changed = not same_size or pixel_hash != baseline.pixel_hash
        if changed:
            thumb = rgba.resize(THUMB, Image.Resampling.BILINEAR).tobytes()
            cells_size = fit_size(math.ceil(width / CELL), math.ceil(height / CELL), MAX_CELL_EDGE)
            cells = rgba.resize(cells_size, Image.Resampling.BOX).tobytes()
        else:
            thumb, cells, cells_size = baseline.thumb, baseline.cells, baseline.cells_size
    if mode == "exact_encoding_only":
        score, rect = None, (0, 0, width, height) if changed else None
    elif changed:
        score = _diff_score(baseline.thumb, thumb) if same_size else 255.0
        rect = (_moved_rect(baseline.cells, cells, cells_size, width, height)
                if same_size and baseline.cells_size == cells_size else (0, 0, width, height))
    else:
        score, rect = 0.0, None
    heartbeat = not changed and captured_at - baseline.last_kept >= HEARTBEAT_SECONDS
    kept = changed or heartbeat
    observations = 1 if baseline is None else baseline.observations + 1
    kept_frames = (0 if baseline is None else baseline.kept_frames) + int(kept)
    last_kept = captured_at if kept else baseline.last_kept
    next_baseline = _Baseline(width, height, png_hash, pixel_hash, thumb, cells, cells_size,
                              captured_at, last_kept, observations, kept_frames)
    return FrameActivity(width, height, changed, kept, heartbeat, rect, score,
                         observations, kept_frames, mode), next_baseline
