"""DXF -> mLaser `.chf` (`scFlie` v9) converter (requires optional `ezdxf` extra)."""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

from .model import (
    ArcGlyph,
    ChfDocument,
    ContourGraph,
    Point2D,
    PolyVertex,
    SegmentGlyph,
)
from .writer import (
    build_circle_contour,
    build_linear_fill_scan,
    build_polyline_contour,
)


def _group_polygons_by_y_bands(
    polygons: Sequence[List[Point2D]], gap_mm: float = 0.8
) -> List[List[List[Point2D]]]:
    """Group closed polygons sharing horizontal scanlines into Y-bands to minimize overscan travel."""
    if not polygons:
        return []
    spans: List[Tuple[float, float, List[Point2D]]] = []
    for poly in polygons:
        if not poly:
            continue
        ys = [p[1] for p in poly]
        spans.append((min(ys), max(ys), poly))
    spans.sort(key=lambda item: item[0], reverse=True)

    bands: List[Tuple[float, float, List[List[Point2D]]]] = []
    for y0, y1, poly in spans:
        if not bands or y1 < bands[-1][0] - gap_mm:
            bands.append((y0, y1, [poly]))
        else:
            bmin, bmax, items = bands[-1]
            items.append(poly)
            bands[-1] = (min(bmin, y0), max(bmax, y1), items)
    return [b[2] for b in bands]


def _single_segment_contour(
    p0: Point2D, p1: Point2D, layer: int = 0, contour_flag: int = 3
) -> ContourGraph:
    length = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
    return ContourGraph(
        tolerance=0.01,
        total_length=length,
        bbox_min=(min(p0[0], p1[0]), min(p0[1], p1[1])),
        bbox_max=(max(p0[0], p1[0]), max(p0[1], p1[1])),
        start_pt=p0,
        end_pt=p1,
        glyphs=[SegmentGlyph(p0=p0, p1=p1)],
        layer=layer,
        contour_flag=contour_flag,
    )


def _arc_contour(
    cx: float, cy: float, r: float, start_deg: float, end_deg: float, layer: int = 0
) -> ContourGraph:
    a0 = math.radians(start_deg)
    a1 = math.radians(end_deg)
    sweep = (a1 - a0) % (2.0 * math.pi)
    if sweep == 0.0:
        sweep = 2.0 * math.pi
    pts = [
        (cx + r * math.cos(a0 + sweep * (i / 16)), cy + r * math.sin(a0 + sweep * (i / 16)))
        for i in range(17)
    ]
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return ContourGraph(
        tolerance=0.01,
        total_length=r * sweep,
        bbox_min=(min(xs), min(ys)),
        bbox_max=(max(xs), max(ys)),
        start_pt=pts[0],
        end_pt=pts[-1],
        glyphs=[ArcGlyph(center=(cx, cy), radius=r, start_angle=a0, end_angle=a0 + sweep)],
        layer=layer,
        contour_flag=3,
    )


def dxf_to_chf(
    dxf_path: str,
    cut_layers: Sequence[str] = ("CUT", "0"),
    fill_layers: Sequence[str] = ("ETCH", "ENGRAVE", "FILL"),
    cut_layer_idx: int = 0,
    fill_layer_idx: int = 6,
    line_spacing: float = 0.10,
    overscan: float = 60.0,
    offset: Point2D = (10.0, 10.0),
    version: int = 9,
) -> ChfDocument:
    """Convert a DXF file into a ready-to-run `ChfDocument` (`scFlie` v9 by default).

    Closed shapes on `fill_layers` are sliced into `CGlyScan` (`gtype = 11`) engraving bands
    placed FIRST on `fill_layer_idx` (Layer 6 cyan). Entities on `cut_layers` are placed
    SECOND on `cut_layer_idx` (Layer 0 green) ordered inner-to-outer (largest closed contour
    marked `contour_flag = 1` LAST).
    """
    try:
        import ezdxf  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "DXF conversion requires ezdxf. Install with: pip install \"mlaser-chf[dxf]\""
        ) from exc

    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()
    ox, oy = offset

    cut_set = {name.upper() for name in cut_layers}
    fill_set = {name.upper() for name in fill_layers}

    fill_polys: List[List[Point2D]] = []
    cut_candidates: List[Tuple[float, bool, ContourGraph]] = []

    def process_entity(ent, layer_name: str) -> None:
        etype = ent.dxftype()
        if layer_name in fill_set:
            if etype == "LWPOLYLINE":
                pts = [(p[0] + ox, p[1] + oy) for p in ent.get_points("xy")]
                if len(pts) >= 3:
                    fill_polys.append(pts)
            elif etype == "CIRCLE":
                cx, cy = ent.dxf.center.x + ox, ent.dxf.center.y + oy
                r = float(ent.dxf.radius)
                pts = [
                    (cx + r * math.cos(2.0 * math.pi * k / 48), cy + r * math.sin(2.0 * math.pi * k / 48))
                    for k in range(48)
                ]
                fill_polys.append(pts)
            elif etype == "POLYLINE":
                for ve in ent.virtual_entities():
                    process_entity(ve, layer_name)
            return

        # Otherwise treat as cut geometry (either explicit cut_set or fallback if layer unrecognized)
        if layer_name not in cut_set and fill_set:
            # Skip unknown non-cut layers only if user passed explicit layers? Better: include non-fill entities as cuts
            pass

        if etype == "CIRCLE":
            cx, cy = ent.dxf.center.x + ox, ent.dxf.center.y + oy
            r = float(ent.dxf.radius)
            c = build_circle_contour(cx, cy, r, layer=cut_layer_idx, contour_flag=2)
            area = 4.0 * r * r
            cut_candidates.append((area, True, c))
        elif etype == "LWPOLYLINE":
            raw_pts = [(p[0] + ox, p[1] + oy, float(p[2])) for p in ent.get_points("xyb")]
            if not raw_pts:
                return
            is_closed = bool(ent.closed)
            c = build_polyline_contour(
                raw_pts, closed=is_closed, layer=cut_layer_idx, contour_flag=(2 if is_closed else 3)
            )
            area = (c.bbox_max[0] - c.bbox_min[0]) * (c.bbox_max[1] - c.bbox_min[1])
            cut_candidates.append((area, is_closed, c))
        elif etype == "LINE":
            p0 = (ent.dxf.start.x + ox, ent.dxf.start.y + oy)
            p1 = (ent.dxf.end.x + ox, ent.dxf.end.y + oy)
            c = _single_segment_contour(p0, p1, layer=cut_layer_idx, contour_flag=3)
            cut_candidates.append((0.0, False, c))
        elif etype == "ARC":
            c = _arc_contour(
                ent.dxf.center.x + ox,
                ent.dxf.center.y + oy,
                float(ent.dxf.radius),
                float(ent.dxf.start_angle),
                float(ent.dxf.end_angle),
                layer=cut_layer_idx,
            )
            cut_candidates.append((0.0, False, c))
        elif etype == "POLYLINE":
            for ve in ent.virtual_entities():
                process_entity(ve, layer_name)

    for ent in msp:
        lname = str(ent.dxf.layer).upper()
        process_entity(ent, lname)

    graphs = []
    # 1. Layer 6 linear fill bands FIRST
    for band in _group_polygons_by_y_bands(fill_polys):
        graphs.append(
            build_linear_fill_scan(
                band,
                layer=fill_layer_idx,
                line_spacing=line_spacing,
                overscan=overscan,
                version=version,
            )
        )

    # 2. Layer 0 cuts sorted small -> large, largest closed contour marked contour_flag=1 LAST
    closed_indices = [idx for idx, (_, is_cl, _) in enumerate(cut_candidates) if is_cl]
    max_closed_idx: Optional[int] = (
        max(closed_indices, key=lambda idx: cut_candidates[idx][0]) if closed_indices else None
    )
    ordered_cuts: List[ContourGraph] = []
    outer_cut: Optional[ContourGraph] = None
    inner_list = []
    for idx, (area, _, c) in enumerate(cut_candidates):
        if idx == max_closed_idx:
            c.contour_flag = 1
            outer_cut = c
        else:
            inner_list.append((area, c))
    inner_list.sort(key=lambda item: item[0])
    ordered_cuts = [item[1] for item in inner_list]
    if outer_cut is not None:
        ordered_cuts.append(outer_cut)

    graphs.extend(ordered_cuts)
    return ChfDocument(version=version, graphs=graphs)
