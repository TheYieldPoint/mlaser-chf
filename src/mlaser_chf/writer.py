"""CRLF writer, high-level geometry builders, and v7<->v9 migrator for `.chf` (`scFlie`)."""

from __future__ import annotations

import copy
import math
from typing import List, Optional, Sequence, Tuple

from .geometry import (
    BSPLINE_TURNAROUND_KNOTS,
    bspline_length,
    poly_perimeter_and_bbox,
    slice_polygons_linear_fill,
)
from .model import (
    ArcGlyph,
    ChfDocument,
    CircleGlyph,
    ContourExGraph,
    ContourGraph,
    CraftsData,
    EllipseArcGlyph,
    GroupGraph,
    GuideCurvePara,
    LwPolylineGlyph,
    Point2D,
    PointGlyph,
    PolyVertex,
    PrimitiveGlyph,
    PwmControl,
    ScanGraph,
    ScanPath,
    SegmentGlyph,
    SplineGlyph,
    TextGraph,
)


def _fmt_pt(pt: Point2D) -> str:
    return f"{pt[0]:.6f},{pt[1]:.6f}"


def _fmt_f(val: float) -> str:
    if abs(val) < 1e-12:
        return "0.0"
    return f"{val:.6f}"


def _write_primitive(out: List[str], idx: int, gly: PrimitiveGlyph, version: int) -> None:
    out.append(f"####Gly: {idx}")
    out.append(str(gly.direction))
    if isinstance(gly, PointGlyph):
        out.append("1")
        out.append(_fmt_pt(gly.pt))
    elif isinstance(gly, SegmentGlyph):
        out.append("2")
        out.append(_fmt_pt(gly.p0))
        out.append(_fmt_pt(gly.p1))
        if version >= 7:
            out.append(str(len(gly.sub_segments)))
            for sa, sb in gly.sub_segments:
                out.append(_fmt_pt(sa))
                out.append(_fmt_pt(sb))
    elif isinstance(gly, ArcGlyph):
        out.append("3")
        out.append(_fmt_pt(gly.center))
        out.append(f"{gly.radius:.6f}")
        out.append(f"{gly.start_angle:.6f}")
        out.append(f"{gly.end_angle:.6f}")
    elif isinstance(gly, CircleGlyph):
        out.append("4")
        out.append(_fmt_pt(gly.center))
        out.append(f"{gly.radius:.6f}")
    elif isinstance(gly, EllipseArcGlyph):
        out.append("5")
        out.append(_fmt_pt(gly.center))
        out.append(_fmt_pt(gly.major_endpoint))
        out.append(f"{gly.minor_ratio:.6f}")
        out.append(f"{gly.start_angle:.6f}")
        out.append(f"{gly.end_angle:.6f}")
    elif isinstance(gly, LwPolylineGlyph):
        out.append("6")
        out.append("1" if gly.closed else "0")
        out.append(str(len(gly.vertices)))
        for v in gly.vertices:
            out.append(_fmt_pt(v.pt))
            out.append(_fmt_f(v.bulge))
    elif isinstance(gly, SplineGlyph):
        out.append("7")
        out.append(str(gly.reserved_a))
        out.append(str(gly.reserved_b))
        out.append(str(len(gly.control_points)))
        for cp in gly.control_points:
            out.append(_fmt_pt(cp))
        out.append(str(len(gly.knots)))
        for kv in gly.knots:
            out.append(_fmt_f(kv))
    else:
        raise TypeError(f"Unsupported glyph: {type(gly)}")


def _write_crafts(out: List[str], crafts: CraftsData) -> None:
    out.append("<Crafts>")
    out.append(str(crafts.kerf_side))
    out.append(_fmt_f(crafts.kerf_width))
    out.append("<PWM Control>")
    out.append(str(crafts.pwm.mode))
    out.append(str(len(crafts.pwm.pairs)))
    for pa, pb in crafts.pwm.pairs:
        out.append(f"{pa:.6f}")
        out.append(f"{pb:.6f}")
    out.append(str(len(crafts.pwm.toggles)))
    for tv in crafts.pwm.toggles:
        out.append(f"{tv:.6f}")
    out.append("<End PWM Control>")
    out.append(_fmt_f(crafts.overcut_len))
    out.append(_fmt_f(crafts.ring_len))
    gc = crafts.guide_curve
    out.extend(
        [
            "<GuideCurve Para>",
            str(gc.leadin_type),
            f"{gc.leadin_angle:.6f}",
            f"{gc.leadin_len:.6f}",
            f"{gc.leadin_radius:.6f}",
            str(gc.lead_enabled),
            str(gc.leadout_type),
            f"{gc.leadout_angle:.6f}",
            f"{gc.leadout_len:.6f}",
            f"{gc.leadout_radius:.6f}",
            "<End GuideCurve Para>",
            "<coolPos Para>",
            str(len(crafts.cool_positions)),
        ]
    )
    for cp in crafts.cool_positions:
        out.append(f"{cp:.6f}")
    out.append("<End coolPos Para>")
    out.append("<End Crafts>")


def _write_contour_body(out: List[str], c: ContourGraph, version: int) -> None:
    out.extend(
        [
            f"{c.tolerance:.6f}",
            "<Glyphs>",
            f"{c.total_length:.6f}",
            _fmt_pt(c.bbox_min),
            _fmt_pt(c.bbox_max),
            _fmt_pt(c.start_pt),
            _fmt_pt(c.end_pt),
            str(len(c.glyphs)),
        ]
    )
    for idx, gly in enumerate(c.glyphs, 1):
        _write_primitive(out, idx, gly, version)
    if version >= 7:
        out.append(str(c.scan_flag))
        out.append(str(len(c.micro_joints)))
        for mj in c.micro_joints:
            out.append(f"{mj.pos:.6f}")
            out.append(str(mj.flag_a))
            out.append(str(mj.flag_b))
    if version >= 8:
        out.extend(["<Vision Feature>", str(c.vision_enabled), "<End Vision Feature>"])
    out.extend(["<End Glyphs>", str(c.layer), str(c.contour_flag)])
    _write_crafts(out, c.crafts)


def _write_group_body(out: List[str], g: GroupGraph, version: int) -> None:
    out.extend(
        [
            _fmt_f(g.total_length) if g.total_length == 0.0 else f"{g.total_length:.6f}",
            _fmt_pt(g.bbox_min),
            _fmt_pt(g.bbox_max),
            _fmt_pt(g.start_pt),
            _fmt_pt(g.end_pt),
            str(len(g.elements)),
        ]
    )
    for idx, elem in enumerate(g.elements, 1):
        out.append(f"####Group elem NO:{idx}")
        _write_contour_body(out, elem, version)
    out.append(str(g.layer))
    out.append(str(g.group_flag))


def write_chf_text(doc: ChfDocument) -> str:
    """Serialize a `ChfDocument` to a CRLF-delimited `.chf` string."""
    v = doc.version
    out: List[str] = ["scFlie", str(v), "<Begin Graphs>", str(len(doc.graphs))]

    for gno, g in enumerate(doc.graphs, 1):
        out.append(f"####graph NO:{gno}")
        out.append(str(g.gtype))
        if isinstance(g, ContourGraph):
            _write_contour_body(out, g, v)
        elif isinstance(g, GroupGraph):
            _write_group_body(out, g, v)
        elif isinstance(g, TextGraph):
            out.extend(
                [
                    _fmt_pt(g.anchor),
                    f"{g.width:.6f}",
                    f"{g.height:.6f}",
                    f"{g.angle:.6f}",
                    g.text,
                    "<Text para>",
                    g.para.font_name,
                    f"{g.para.char_spacing:.6f}",
                    f"{g.para.line_spacing:.6f}",
                    f"{g.para.scale_ratio:.6f}",
                    "<End Text para>",
                ]
            )
            _write_group_body(out, g.group, v)
        elif isinstance(g, ScanGraph):
            _write_group_body(out, g.group, v)
            out.append("<Scan path>")
            out.append(str(len(g.scan_path.paths)))
            for p_idx, p_contour in enumerate(g.scan_path.paths, 1):
                out.append(f"####Path:{p_idx}")
                _write_contour_body(out, p_contour, v)
            if v >= 9:
                out.append(str(g.scan_path.scan_mode))
            out.append("<End Scan path>")
        elif isinstance(g, ContourExGraph):
            _write_group_body(out, g.group, v)
            out.append(str(len(g.links)))
            for l_idx, lk in enumerate(g.links, 1):
                out.extend(
                    [
                        f"####ContourEx link info:{l_idx}",
                        str(lk.int_a),
                        str(lk.int_b),
                        f"{lk.values[0]:.6f}",
                        f"{lk.values[1]:.6f}",
                        f"{lk.values[2]:.6f}",
                        f"{lk.values[3]:.6f}",
                        _fmt_pt(lk.pt_a),
                        _fmt_pt(lk.pt_b),
                    ]
                )
        else:
            raise TypeError(f"Unsupported graph type: {type(g)}")

    out.append("<End Graphs>")
    if v >= 8:
        out.append("<Begin Vision>")
        out.append(str(len(doc.vision_ids)))
        for vid in doc.vision_ids:
            out.append(str(vid))
        out.append("<End Vision>")

    out.extend(
        [
            str(doc.footer_bool),
            _fmt_f(doc.footer_double),
            _fmt_pt(doc.footer_pt_a),
            _fmt_pt(doc.footer_pt_b),
        ]
    )
    out.extend(doc.trailing_sections)
    out.append("eof")
    return "\r\n".join(out) + "\r\n"


def write_chf_file(doc: ChfDocument, path: str) -> None:
    """Write a `ChfDocument` to disk with CRLF line endings."""
    text = write_chf_text(doc)
    with open(path, "wb") as f:
        f.write(text.encode("utf-8"))


def build_circle_contour(
    cx: float, cy: float, radius: float, layer: int = 0, contour_flag: int = 2
) -> ContourGraph:
    """Create a closed `gtype = 8` circle contour."""
    sx, sy = cx + radius, cy
    return ContourGraph(
        tolerance=0.01,
        total_length=2.0 * math.pi * radius,
        bbox_min=(cx - radius, cy - radius),
        bbox_max=(cx + radius, cy + radius),
        start_pt=(sx, sy),
        end_pt=(sx, sy),
        glyphs=[CircleGlyph(center=(cx, cy), radius=radius)],
        layer=layer,
        contour_flag=contour_flag,
    )


def build_polyline_contour(
    verts_bulge: Sequence[Tuple[float, float, float]],
    closed: bool = True,
    layer: int = 0,
    contour_flag: int = 2,
) -> ContourGraph:
    """Create a `gtype = 8` LWPolyline contour from `(x, y, bulge)` tuples."""
    if not verts_bulge:
        raise ValueError("Polyline requires at least 1 vertex")
    verts = [PolyVertex(pt=(x, y), bulge=b) for x, y, b in verts_bulge]
    perim, bmin, bmax = poly_perimeter_and_bbox(verts, closed=closed)
    return ContourGraph(
        tolerance=0.01,
        total_length=perim,
        bbox_min=bmin,
        bbox_max=bmax,
        start_pt=verts[0].pt,
        end_pt=verts[0].pt if closed else verts[-1].pt,
        glyphs=[LwPolylineGlyph(closed=closed, vertices=verts)],
        layer=layer,
        contour_flag=contour_flag,
    )


def build_scan_from_segments(
    on_segs: Sequence[Tuple[float, float, float, int]],
    layer: int = 6,
    overscan: float = 60.0,
    version: int = 9,
) -> ScanGraph:
    """Build a `CGlyScan` (`gtype = 11`) from ordered `(x_start, x_end, y, dir)` strokes."""
    if not on_segs:
        raise ValueError("Linear fill scan requires at least one ON segment")

    m_elems = len(on_segs)
    xs_on = [v for s in on_segs for v in (s[0], s[1])]
    ys_on = [s[2] for s in on_segs]

    elements: List[ContourGraph] = []
    for xs, xe, y, _ in on_segs:
        seg_len = abs(xe - xs)
        elements.append(
            ContourGraph(
                tolerance=0.01,
                total_length=seg_len,
                bbox_min=(min(xs, xe), y),
                bbox_max=(max(xs, xe), y),
                start_pt=(xs, y),
                end_pt=(xe, y),
                glyphs=[SegmentGlyph(p0=(xs, y), p1=(xe, y))],
                layer=layer,
                contour_flag=2,
            )
        )

    group = GroupGraph(
        total_length=0.0,
        bbox_min=(min(xs_on), min(ys_on)),
        bbox_max=(max(xs_on), max(ys_on)),
        start_pt=(on_segs[0][0], on_segs[0][2]),
        end_pt=(on_segs[-1][1], on_segs[-1][2]),
        elements=elements,
        layer=layer,
        group_flag=1,
    )

    scan_glys: List[PrimitiveGlyph] = []
    pts_x: List[float] = []
    pts_y: List[float] = []
    pwm_marks: List[float] = []
    cum = 0.0

    xs0, _, y0, d0 = on_segs[0]
    p_first: Point2D
    if version >= 9 and overscan > 0.0:
        p_lead_in = (xs0 - d0 * overscan, y0)
        scan_glys.append(SegmentGlyph(p0=p_lead_in, p1=(xs0, y0)))
        pts_x.extend([p_lead_in[0], xs0])
        pts_y.extend([y0, y0])
        cum += overscan
        p_first = p_lead_in
    else:
        p_first = (xs0, y0)

    for i, (xs, xe, y, d) in enumerate(on_segs):
        l_on = abs(xe - xs)
        if version >= 9:
            pwm_marks.append(cum)
        scan_glys.append(SegmentGlyph(p0=(xs, y), p1=(xe, y)))
        pts_x.extend([xs, xe])
        pts_y.extend([y, y])
        cum += l_on
        if version >= 9:
            pwm_marks.append(cum)

        if i == m_elems - 1:
            break

        if version < 9:
            pwm_marks.append(cum)

        n_xs, _, n_y, _ = on_segs[i + 1]
        if abs(n_y - y) < 1e-6:
            l_off = abs(n_xs - xe)
            scan_glys.append(SegmentGlyph(p0=(xe, y), p1=(n_xs, n_y)))
            cum += l_off
        else:
            p0 = (xe + d * overscan, y)
            p5 = (n_xs + d * overscan, n_y)
            x_ext = max(p0[0], p5[0]) if d > 0 else min(p0[0], p5[0])
            ctrl: List[Point2D] = [
                p0,
                (x_ext + d * 0.4, y),
                (x_ext + d * 2.4, y),
                (x_ext + d * 2.8, n_y),
                (x_ext + d * 0.8, n_y),
                p5,
            ]
            l_out = abs(p0[0] - xe)
            l_turn = bspline_length(ctrl, BSPLINE_TURNAROUND_KNOTS, steps=14)
            l_in = abs(n_xs - p5[0])
            scan_glys.append(SegmentGlyph(p0=(xe, y), p1=p0))
            scan_glys.append(SplineGlyph(control_points=ctrl, knots=list(BSPLINE_TURNAROUND_KNOTS)))
            scan_glys.append(SegmentGlyph(p0=p5, p1=(n_xs, n_y)))
            for cx, cy in ctrl:
                pts_x.append(cx)
                pts_y.append(cy)
            cum += l_out + l_turn + l_in

        if version < 9:
            pwm_marks.append(cum)

    xs_last, xe_last, y_last, d_last = on_segs[-1]
    p_last: Point2D
    if version >= 9 and overscan > 0.0:
        p_lead_out = (xe_last + d_last * overscan, y_last)
        scan_glys.append(SegmentGlyph(p0=(xe_last, y_last), p1=p_lead_out))
        pts_x.extend([xe_last, p_lead_out[0]])
        pts_y.extend([y_last, y_last])
        cum += overscan
        p_last = p_lead_out
    else:
        p_last = (xe_last, y_last)

    tot_len = cum
    pwm_fracs = [m / tot_len for m in pwm_marks] if tot_len > 0 else []

    scan_contour = ContourGraph(
        tolerance=0.01,
        total_length=tot_len,
        bbox_min=(min(pts_x), min(pts_y)),
        bbox_max=(max(pts_x), max(pts_y)),
        start_pt=p_first,
        end_pt=p_last,
        glyphs=scan_glys,
        scan_flag=4,
        micro_joints=[],
        vision_enabled=0,
        layer=layer,
        contour_flag=1,
        crafts=CraftsData(pwm=PwmControl(mode=3, pairs=[], toggles=pwm_fracs)),
    )
    return ScanGraph(group=group, scan_path=ScanPath(paths=[scan_contour], scan_mode=4))


def build_linear_fill_scan(
    contours: Sequence[Sequence[Point2D]],
    layer: int = 6,
    line_spacing: float = 0.10,
    overscan: float = 60.0,
    version: int = 9,
) -> ScanGraph:
    """Slice closed polygons into horizontal raster rows and emit a valid `CGlyScan` (`gtype = 11`)."""
    rows = slice_polygons_linear_fill(contours, line_spacing=line_spacing)
    if not rows:
        raise ValueError("Closed contours produced zero scanline fill segments")
    on_segs: List[Tuple[float, float, float, int]] = []
    for row_idx, (y, segs) in enumerate(rows):
        d = 1 if row_idx % 2 == 0 else -1
        for xs, xe in segs:
            on_segs.append((xs, xe, y, d))
    return build_scan_from_segments(on_segs, layer=layer, overscan=overscan, version=version)


def _segments_from_scan_graph(
    scan: ScanGraph, min_seg_len: float = 0.025
) -> List[Tuple[float, float, float, int]]:
    """Extract ordered ON `(x_start, x_end, y, dir)` strokes from an existing `ScanGraph`."""
    if not scan.scan_path.paths:
        return []
    p = scan.scan_path.paths[0]
    pwms = p.crafts.pwm.toggles
    m_elems = len(scan.group.elements)
    tot_len = p.total_length
    is_v9_style = len(pwms) == 2 * m_elems

    # Reconstruct ON segments in raster traversal order using the PWM table
    on_segs: List[Tuple[float, float, float, int]] = []
    cum = 0.0
    for gly in p.glyphs:
        if isinstance(gly, SegmentGlyph):
            length = math.hypot(gly.p1[0] - gly.p0[0], gly.p1[1] - gly.p0[1])
            if tot_len > 0 and pwms:
                f_mid = (cum + 0.5 * length) / tot_len
                toggles = sum(1 for pv in pwms if pv <= f_mid)
                is_on = (toggles % 2 == 1) if is_v9_style else (toggles % 2 == 0)
            else:
                is_on = True
            if is_on and length >= min_seg_len:
                d = 1 if gly.p1[0] >= gly.p0[0] else -1
                on_segs.append((gly.p0[0], gly.p1[0], gly.p0[1], d))
            cum += length
        elif isinstance(gly, SplineGlyph):
            cum += bspline_length(gly.control_points, gly.knots, steps=14)
    return on_segs


def migrate_scan_version(
    doc: ChfDocument, target_version: int = 9, overscan: float = 60.0
) -> ChfDocument:
    """Return a copy of `doc` converted cleanly to `target_version` (7 or 9)."""
    out = copy.deepcopy(doc)
    out.version = target_version
    new_graphs = []
    for g in out.graphs:
        if isinstance(g, ScanGraph):
            on_segs = _segments_from_scan_graph(g)
            if on_segs:
                new_graphs.append(
                    build_scan_from_segments(
                        on_segs, layer=g.layer, overscan=overscan, version=target_version
                    )
                )
            else:
                new_graphs.append(g)
        else:
            new_graphs.append(g)
    out.graphs = new_graphs
    return out
