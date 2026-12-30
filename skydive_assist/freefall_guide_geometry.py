"""Scoped guide-arrow geometry adapted from Freefall (MIT).

Source: https://github.com/walidboulanouar/freefall/blob/548a00995765f6f5c8c3d8b6a3b9ddf98026ba88/app/Sources/FreefallCore/DrawGeometry.swift
Source blob: ee66edd095d45acc6ec8c0d6b58cd96f2e15b6b3
Direct ports of arrowToElement, edgePoint, headAngle/headCorners and
bounding: diagonal approach, short-of-edge tip, and two arrowhead corners.
Adapted to integer Windows pixels and the narrower Aero guide authority:
no fallback outside the selected client, local fixed marker geometry only,
bounded stroke footprint, no overlap with the separately reviewed label.
No model coordinates, capture, OS API or input authority enter this module.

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
import math


@dataclass(frozen=True)
class GuideArrow:
    start: tuple[int, int]
    tip: tuple[int, int]
    head: tuple[tuple[int, int], tuple[int, int]]
    bounds: tuple[int, int, int, int]


def _rect(value):
    return (type(value) is tuple and len(value) == 4
            and all(type(v) is int and -(2**31) <= v < 2**31 for v in value)
            and value[0] < value[2] and value[1] < value[3])


def _inside_point(rect, point, margin=0):
    l, t, r, b = rect
    x, y = point
    return l + margin <= x < r - margin and t + margin <= y < b - margin


def _inside_rect(outer, inner):
    l, t, r, b = outer
    return l <= inner[0] < inner[2] <= r and t <= inner[1] < inner[3] <= b


def _intersects(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _edge_point(rect, start, center):
    """Port of DrawGeometry.edgePoint(of:from:center:)."""
    dx, dy = start[0] - center[0], start[1] - center[1]
    if dx == 0 and dy == 0:
        return center
    tx = math.inf if dx == 0 else (rect[2] - rect[0]) / 2 / abs(dx)
    ty = math.inf if dy == 0 else (rect[3] - rect[1]) / 2 / abs(dy)
    scale = min(tx, ty, 1)
    return (center[0] + dx * scale, center[1] + dy * scale)


def _head_corners(tip, angle, size=14):
    """Port of DrawGeometry.headCorners(tip:angle:size:)."""
    spread = math.pi / 7
    return tuple((tip[0] - math.cos(angle + sign * spread) * size,
                  tip[1] - math.sin(angle + sign * spread) * size)
                 for sign in (-1, 1))


def scoped_guide_arrow(client, center, radius, label):
    """Arrow to an already approved ring, or None when no safe fit exists.

    The Freefall diagonal-corner search and edge/head geometry are retained.
    Unlike upstream's full-display fallback, every complete painted pixel
    footprint (including 5px pen padding) must fit the exact approved
    client and not intersect the label. This is decorative guidance only.
    """
    if (not _rect(client) or not _rect(label) or not _inside_rect(client, label)
            or type(center) is not tuple or len(center) != 2
            or any(type(v) is not int for v in center)
            or not _inside_point(client, center)
            or type(radius) is not int or not 1 <= radius <= 64):
        return None
    x, y = center
    el = (x - radius, y - radius, x + radius, y + radius)
    inset = (el[0] - 6, el[1] - 6, el[2] + 6, el[3] + 6)
    reach = 90
    for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        start = ((el[0] if dx < 0 else el[2]) + dx * reach,
                 (el[1] if dy < 0 else el[3]) + dy * reach * .6)
        if not _inside_point(client, start, margin=12):
            continue
        tip = _edge_point(inset, start, center)
        angle = math.atan2(tip[1] - start[1], tip[0] - start[0])
        heads = _head_corners(tip, angle)
        points = tuple((round(a), round(b)) for a, b in (start, tip, *heads))
        # Bounding port with local half-open integer rectangle and 3px
        # padding for the thickest 5px outline.
        bounds = (min(p[0] for p in points) - 3,
                  min(p[1] for p in points) - 3,
                  max(p[0] for p in points) + 4,
                  max(p[1] for p in points) + 4)
        if not _inside_rect(client, bounds) or _intersects(bounds, label):
            continue
        return GuideArrow(points[0], points[1], (points[2], points[3]), bounds)
    return None
