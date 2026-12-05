"""Pure-stdlib SVG dark-viewport renderer for `.chf` laser job verification."""

from __future__ import annotations

import html
import math
from typing import List, Tuple

from .geometry import bspline_length, bspline_sample, glyph_length_and_points
from .model import (
    ChfDocument,
    CircleGlyph,
    ContourExGraph,
    ContourGraph,
    GroupGraph,
    Point2D,
    ScanGraph,
    SegmentGlyph,
    SplineGlyph,
    TextGraph,
)

_LAYER_COLORS = {
    0: "#1ee12d",  # Green: primary cut
    1: "#f5c542",  # Yellow
    6: "#78e1ff",  # Cyan: engraving / linear fill
    8: "#ff8c42",
    10: "#c77dff",
}


def _collect_doc_bounds(doc: ChfDocument) -> Tuple[float, float, float, float]:
    xs: List[float] = []
    ys: List[float] = []

    def add_contour(c: ContourGraph) -> None:
        xs.extend([c.bbox_min[0], c.bbox_max[0]])
        ys.extend([c.bbox_min[1], c.bbox_max[1]])

    for g in doc.graphs:
        if isinstance(g, ContourGraph):
            add_contour(g)
        elif isinstance(g, GroupGraph):
            xs.extend([g.bbox_min[0], g.bbox_max[0]])
            ys.extend([g.bbox_min[1], g.bbox_max[1]])
        elif isinstance(g, (TextGraph, ContourExGraph)):
            xs.extend([g.group.bbox_min[0], g.group.bbox_max[0]])
            ys.extend([g.group.bbox_min[1], g.group.bbox_max[1]])
        elif isinstance(g, ScanGraph):
            if g.scan_path.paths:
                add_contour(g.scan_path.paths[0])
            else:
                xs.extend([g.group.bbox_min[0], g.group.bbox_max[0]])
                ys.extend([g.group.bbox_min[1], g.group.bbox_max[1]])

    if not xs:
        return (0.0, 0.0, 100.0, 100.0)
    return (min(xs), min(ys), max(xs), max(ys))


def render_svg(doc: ChfDocument, width_px: int = 1200, padding_mm: float = 5.0) -> str:
    """Render `ChfDocument` as a dark-theme SVG showing PWM-ON (cyan) vs PWM-OFF (gray) vs cuts."""
    min_x, min_y, max_x, max_y = _collect_doc_bounds(doc)
    min_x -= padding_mm
    min_y -= padding_mm
    max_x += padding_mm
    max_y += padding_mm
    span_x = max(1e-3, max_x - min_x)
    span_y = max(1e-3, max_y - min_y)
    scale = width_px / span_x
    height_px = max(120, int(round(span_y * scale)))

    def sx(x: float) -> float:
        return (x - min_x) * scale

    def sy(y: float) -> float:
        return (max_y - y) * scale

    def draw_contour(c: ContourGraph, parts: List[str], stroke_override: str = "") -> None:
        color = stroke_override or _LAYER_COLORS.get(c.layer, "#ffffff")
        for gly in c.glyphs:
            if isinstance(gly, CircleGlyph):
                parts.append(
                    f'<circle cx="{sx(gly.center[0]):.2f}" cy="{sy(gly.center[1]):.2f}" '
                    f'r="{gly.radius * scale:.2f}" fill="none" stroke="{color}" stroke-width="1.3"/>'
                )
            else:
                _, pts = glyph_length_and_points(gly, spline_steps=14)
                if len(pts) >= 2:
                    d_pts = " ".join(f"{sx(px):.2f},{sy(py):.2f}" for px, py in pts)
                    parts.append(
                        f'<polyline points="{d_pts}" fill="none" stroke="{color}" stroke-width="1.3"/>'
                    )

    gray_lines: List[str] = []
    cyan_lines: List[str] = []
    cut_elems: List[str] = []

    for g in doc.graphs:
        if isinstance(g, ContourGraph):
            draw_contour(g, cut_elems)
        elif isinstance(g, GroupGraph):
            for el in g.elements:
                draw_contour(el, cut_elems)
        elif isinstance(g, (TextGraph, ContourExGraph)):
            for el in g.group.elements:
                draw_contour(el, cut_elems)
        elif isinstance(g, ScanGraph):
            if not g.scan_path.paths:
                continue
            sp = g.scan_path.paths[0]
            pwms = sp.crafts.pwm.toggles
            m_elems = len(g.group.elements)
            is_v9_style = len(pwms) == 2 * m_elems
            tot_len = sp.total_length
            cum = 0.0
            on_color = _LAYER_COLORS.get(g.layer, "#78e1ff")
            for gly in sp.glyphs:
                if isinstance(gly, SegmentGlyph):
                    length = math.hypot(gly.p1[0] - gly.p0[0], gly.p1[1] - gly.p0[1])
                    is_on = True
                    if tot_len > 0 and pwms:
                        f_mid = (cum + 0.5 * length) / tot_len
                        toggles = sum(1 for pv in pwms if pv <= f_mid)
                        is_on = (toggles % 2 == 1) if is_v9_style else (toggles % 2 == 0)
                    line_svg = (
                        f'<line x1="{sx(gly.p0[0]):.2f}" y1="{sy(gly.p0[1]):.2f}" '
                        f'x2="{sx(gly.p1[0]):.2f}" y2="{sy(gly.p1[1]):.2f}" '
                    )
                    if is_on:
                        cyan_lines.append(line_svg + f'stroke="{on_color}" stroke-width="1.1"/>')
                    else:
                        gray_lines.append(line_svg + 'stroke="#58606a" stroke-width="0.7" opacity="0.75"/>')
                    cum += length
                elif isinstance(gly, SplineGlyph):
                    pts = bspline_sample(gly.control_points, gly.knots, steps=14)
                    if len(pts) >= 2:
                        d_pts = " ".join(f"{sx(px):.2f},{sy(py):.2f}" for px, py in pts)
                        gray_lines.append(
                            f'<polyline points="{d_pts}" fill="none" stroke="#6c7580" stroke-width="0.7" opacity="0.75"/>'
                        )
                    cum += bspline_length(gly.control_points, gly.knots, steps=14)

    title = html.escape(f"mLaser CHF scFlie v{doc.version} ({len(doc.graphs)} graphs)")
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width_px}" height="{height_px}" '
        f'viewBox="0 0 {width_px} {height_px}">',
        f"  <title>{title}</title>",
        f'  <rect width="{width_px}" height="{height_px}" fill="#0a0c0e"/>',
        '  <g id="pwm-off-overscan">',
        *("    " + ln for ln in gray_lines),
        "  </g>",
        '  <g id="pwm-on-fill">',
        *("    " + ln for ln in cyan_lines),
        "  </g>",
        '  <g id="vector-contours">',
        *("    " + ln for ln in cut_elems),
        "  </g>",
        "</svg>",
    ]
    return "\n".join(svg) + "\n"
