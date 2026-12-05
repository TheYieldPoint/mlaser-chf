"""Geometric helpers matching mLaser's exact B-spline, bulge arc, and scanline fill math."""

from __future__ import annotations

import math
from typing import List, Sequence, Tuple

from .model import (
    ArcGlyph,
    CircleGlyph,
    EllipseArcGlyph,
    LwPolylineGlyph,
    Point2D,
    PointGlyph,
    PolyVertex,
    PrimitiveGlyph,
    SegmentGlyph,
    SplineGlyph,
)

# Exact knot vector emitted by mLaser CADModule.dll for 6-point scanline turnaround splines
BSPLINE_TURNAROUND_KNOTS: Tuple[float, ...] = (0.0, 0.0, 0.0, 0.0, 0.05, 0.95, 1.0, 1.0, 1.0, 1.0)


def bspline_eval(ctrl: Sequence[Point2D], knots: Sequence[float], t: float, degree: int = 3) -> Point2D:
    """Evaluate a clamped cubic B-spline at parameter t in [0, 1] using Cox-de Boor."""
    n = len(ctrl) - 1
    if n < degree:
        return ctrl[-1] if t >= 0.5 else ctrl[0]
    t_max = knots[-1]
    t_min = knots[0]
    if t <= t_min:
        return ctrl[0]
    if t >= t_max:
        return ctrl[-1]

    k = degree
    while k < n and not (knots[k] <= t < knots[k + 1]):
        k += 1

    d = [[ctrl[j + k - degree][0], ctrl[j + k - degree][1]] for j in range(degree + 1)]
    for r in range(1, degree + 1):
        for j in range(degree, r - 1, -1):
            denom = knots[j + 1 + k - r] - knots[j + k - degree]
            alpha = 0.0 if abs(denom) < 1e-12 else (t - knots[j + k - degree]) / denom
            d[j][0] = (1.0 - alpha) * d[j - 1][0] + alpha * d[j][0]
            d[j][1] = (1.0 - alpha) * d[j - 1][1] + alpha * d[j][1]
    return (d[degree][0], d[degree][1])


def bspline_sample(ctrl: Sequence[Point2D], knots: Sequence[float], steps: int = 14) -> List[Point2D]:
    """Sample a B-spline into `steps + 1` points (default 14 steps matching mLaser)."""
    if not ctrl:
        return []
    t0 = knots[0] if knots else 0.0
    t1 = knots[-1] if knots else 1.0
    return [bspline_eval(ctrl, knots, t0 + (t1 - t0) * (i / steps)) for i in range(steps + 1)]


def bspline_length(ctrl: Sequence[Point2D], knots: Sequence[float], steps: int = 14) -> float:
    """Compute polygonal chord length of a cubic B-spline using `steps` intervals."""
    pts = bspline_sample(ctrl, knots, steps=steps)
    return sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))


def bulge_arc_points(p0: Point2D, p1: Point2D, bulge: float, steps: int = 16) -> List[Point2D]:
    """Approximate an AutoCAD bulge segment between p0 and p1 into `steps + 1` points."""
    if abs(bulge) < 1e-9:
        return [p0, p1]
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    chord = math.hypot(dx, dy)
    if chord < 1e-12:
        return [p0, p1]
    theta = 4.0 * math.atan(bulge)
    radius = chord / (2.0 * math.sin(abs(theta) * 0.5))
    # Signed distance from chord midpoint to circle center
    cot_half = (1.0 - bulge * bulge) / (2.0 * bulge)
    cx = 0.5 * (p0[0] + p1[0]) - 0.5 * dy * cot_half
    cy = 0.5 * (p0[1] + p1[1]) + 0.5 * dx * cot_half
    a0 = math.atan2(p0[1] - cy, p0[0] - cx)
    pts: List[Point2D] = []
    for i in range(steps + 1):
        a = a0 + theta * (i / steps)
        pts.append((cx + radius * math.cos(a), cy + radius * math.sin(a)))
    pts[0] = p0
    pts[-1] = p1
    return pts


def poly_perimeter_and_bbox(
    vertices: Sequence[PolyVertex], closed: bool
) -> Tuple[float, Point2D, Point2D]:
    """Compute total arc length and tight XY bounding box for an LWPolyline."""
    if not vertices:
        return 0.0, (0.0, 0.0), (0.0, 0.0)
    perim = 0.0
    xs: List[float] = []
    ys: List[float] = []
    count = len(vertices) if closed else max(0, len(vertices) - 1)
    for i in range(count):
        v0 = vertices[i]
        v1 = vertices[(i + 1) % len(vertices)]
        pts = bulge_arc_points(v0.pt, v1.pt, v0.bulge, steps=16)
        for px, py in pts:
            xs.append(px)
            ys.append(py)
        chord = math.hypot(v1.pt[0] - v0.pt[0], v1.pt[1] - v0.pt[1])
        if abs(v0.bulge) < 1e-8:
            perim += chord
        else:
            theta = 4.0 * math.atan(abs(v0.bulge))
            radius = chord / (2.0 * math.sin(theta * 0.5))
            perim += radius * theta
    if not xs:
        xs = [v.pt[0] for v in vertices]
        ys = [v.pt[1] for v in vertices]
    return perim, (min(xs), min(ys)), (max(xs), max(ys))


def glyph_length_and_points(glyph: PrimitiveGlyph, spline_steps: int = 14) -> Tuple[float, List[Point2D]]:
    """Return `(arc_length, sampled_points)` for any primitive glyph `1..7`."""
    if isinstance(glyph, PointGlyph):
        return 0.0, [glyph.pt]
    if isinstance(glyph, SegmentGlyph):
        return math.hypot(glyph.p1[0] - glyph.p0[0], glyph.p1[1] - glyph.p0[1]), [glyph.p0, glyph.p1]
    if isinstance(glyph, ArcGlyph):
        sweep = glyph.end_angle - glyph.start_angle
        if abs(sweep) < 1e-12:
            sweep = 2.0 * math.pi
        pts = [
            (
                glyph.center[0] + glyph.radius * math.cos(glyph.start_angle + sweep * (i / 24)),
                glyph.center[1] + glyph.radius * math.sin(glyph.start_angle + sweep * (i / 24)),
            )
            for i in range(25)
        ]
        return abs(glyph.radius * sweep), pts
    if isinstance(glyph, CircleGlyph):
        pts = [
            (
                glyph.center[0] + glyph.radius * math.cos(2.0 * math.pi * (i / 36)),
                glyph.center[1] + glyph.radius * math.sin(2.0 * math.pi * (i / 36)),
            )
            for i in range(37)
        ]
        return 2.0 * math.pi * glyph.radius, pts
    if isinstance(glyph, EllipseArcGlyph):
        a = math.hypot(
            glyph.major_endpoint[0] - glyph.center[0],
            glyph.major_endpoint[1] - glyph.center[1],
        )
        b = a * glyph.minor_ratio
        rot = math.atan2(
            glyph.major_endpoint[1] - glyph.center[1],
            glyph.major_endpoint[0] - glyph.center[0],
        )
        sweep = glyph.end_angle - glyph.start_angle
        if abs(sweep) < 1e-12:
            sweep = 2.0 * math.pi
        pts = []
        for i in range(37):
            t = glyph.start_angle + sweep * (i / 36)
            lx = a * math.cos(t)
            ly = b * math.sin(t)
            pts.append(
                (
                    glyph.center[0] + lx * math.cos(rot) - ly * math.sin(rot),
                    glyph.center[1] + lx * math.sin(rot) + ly * math.cos(rot),
                )
            )
        length = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))
        return length, pts
    if isinstance(glyph, LwPolylineGlyph):
        pts: List[Point2D] = []
        n = len(glyph.vertices)
        seg_count = n if glyph.closed else max(0, n - 1)
        length = 0.0
        for i in range(seg_count):
            v0 = glyph.vertices[i]
            v1 = glyph.vertices[(i + 1) % n]
            arc_p = bulge_arc_points(v0.pt, v1.pt, v0.bulge, steps=16)
            if pts:
                pts.extend(arc_p[1:])
            else:
                pts.extend(arc_p)
            chord = math.hypot(v1.pt[0] - v0.pt[0], v1.pt[1] - v0.pt[1])
            if abs(v0.bulge) < 1e-8:
                length += chord
            else:
                theta = 4.0 * math.atan(abs(v0.bulge))
                length += (chord / (2.0 * math.sin(theta * 0.5))) * theta
        if not pts and glyph.vertices:
            pts = [v.pt for v in glyph.vertices]
        return length, pts
    if isinstance(glyph, SplineGlyph):
        pts = bspline_sample(glyph.control_points, glyph.knots, steps=spline_steps)
        length = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(len(pts) - 1))
        return length, pts
    raise TypeError(f"Unsupported glyph type: {type(glyph)}")


def slice_polygons_linear_fill(
    contours: Sequence[Sequence[Point2D]],
    line_spacing: float = 0.10,
    min_seg_len: float = 0.03,
    merge_gap: float = 0.03,
) -> List[Tuple[float, List[Tuple[float, float]]]]:
    """Slice closed polygons (even-odd hole support) into bidirectional horizontal scan rows.

    Returns ``[(y, [(x_start, x_end), ...]), ...]`` alternating L->R and R->L per row.
    Tiny intra-row gaps ``< merge_gap`` are bridged and slivers ``< min_seg_len`` dropped so
    6-decimal normalized PWM toggle fractions stay strictly monotonic.
    """
    if not contours:
        return []
    ys_all = [pt[1] for poly in contours for pt in poly]
    y_min = math.ceil((min(ys_all) + 1e-4) / line_spacing) * line_spacing
    y_max = math.floor((max(ys_all) - 1e-4) / line_spacing) * line_spacing

    rows: List[Tuple[float, List[Tuple[float, float]]]] = []
    n_steps = int(round((y_max - y_min) / line_spacing)) + 1
    for step in range(max(0, n_steps)):
        y = round(y_min + step * line_spacing, 6)
        xs: List[float] = []
        for poly in contours:
            n = len(poly)
            for i in range(n):
                x1, y1 = poly[i]
                x2, y2 = poly[(i + 1) % n]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    x_int = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                    xs.append(x_int)
        xs.sort()
        if len(xs) < 2:
            continue
        raw_segs: List[Tuple[float, float]] = []
        for i in range(0, len(xs) - 1, 2):
            xa, xb = xs[i], xs[i + 1]
            if xb - xa > 1e-5:
                if raw_segs and xa - raw_segs[-1][1] < merge_gap:
                    raw_segs[-1] = (raw_segs[-1][0], max(raw_segs[-1][1], xb))
                else:
                    raw_segs.append((xa, xb))
        segs = [(xa, xb) for (xa, xb) in raw_segs if (xb - xa) >= min_seg_len]
        if not segs:
            continue
        if len(rows) % 2 == 1:
            segs = [(xb, xa) for (xa, xb) in reversed(segs)]
        rows.append((y, segs))
    return rows
