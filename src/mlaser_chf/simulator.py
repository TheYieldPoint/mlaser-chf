"""Hardware-level fiber laser execution simulator for Gweike mLaser / NexCut `.chf` jobs."""

from __future__ import annotations

import json
import math
import os
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .geometry import bspline_length, bspline_sample, glyph_length_and_points
from .model import (
    ChfDocument,
    ContourExGraph,
    ContourGraph,
    GroupGraph,
    Point2D,
    ScanGraph,
    SegmentGlyph,
    SplineGlyph,
    TextGraph,
)


@dataclass
class SimMove:
    """Single atomic motion or pierce event in the simulated laser head trajectory."""

    kind: str  # rapid | pierce | engrave | cut | scan_off | scan_turn | danger_burn
    x0: float
    y0: float
    x1: float
    y1: float
    beam_on: bool
    layer: int
    graph_idx: int
    is_overscan_or_turn: bool
    duration_s: float
    length_mm: float


@dataclass
class SimDiagnostics:
    """Aggregated hardware telemetry and safety verdict from simulating a `ChfDocument`."""

    controller_mode: str
    total_time_s: float = 0.0
    engrave_time_s: float = 0.0
    cut_time_s: float = 0.0
    rapid_time_s: float = 0.0
    pierce_time_s: float = 0.0
    beam_on_mm: float = 0.0
    beam_off_scan_mm: float = 0.0
    rapid_mm: float = 0.0
    pierce_count: int = 0
    danger_burn_mm: float = 0.0
    turnaround_burn_count: int = 0
    polarity_inverted: bool = False
    engrave_after_cut: bool = False
    outer_before_inner: bool = False
    travel_bbox: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    part_bbox: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    verdict: str = "SAFE"
    issues: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class SimulationResult:
    """Complete simulation trace (`moves`) and safety summary (`diagnostics`)."""

    moves: List[SimMove]
    diagnostics: SimDiagnostics


def _split_interval_by_pwms(
    c0: float,
    c1: float,
    norm_len: float,
    pwms: List[float],
    start_on: bool,
) -> List[Tuple[float, float, bool]]:
    """Split cumulative length `[c0, c1]` at any PWM toggle fractions strictly inside `(c0, c1)`."""
    if c1 <= c0 or norm_len <= 0.0 or not pwms:
        return [(c0, c1, start_on)]

    f0 = c0 / norm_len
    f1 = c1 / norm_len
    k_start = bisect_right(pwms, f0)
    cuts = [c0]
    states = [(start_on ^ ((k_start % 2) == 1))]

    cur_on = states[0]
    idx = k_start
    while idx < len(pwms) and pwms[idx] < f1:
        c_split = pwms[idx] * norm_len
        if c_split - cuts[-1] <= 1e-4:
            cur_on = not cur_on
            states[-1] = cur_on
        elif c1 - c_split > 1e-4:
            cuts.append(c_split)
            cur_on = not cur_on
            states.append(cur_on)
        idx += 1
    cuts.append(c1)

    return [(cuts[i], cuts[i + 1], states[i]) for i in range(len(states))]


def _build_row_intervals(group: GroupGraph) -> Dict[int, List[Tuple[float, float]]]:
    """Index `Group elem` fill X-intervals bucketed by integer 0.01 mm Y row."""
    rows: Dict[int, List[Tuple[float, float]]] = {}
    for el in group.elements:
        if el.glyphs and isinstance(el.glyphs[0], SegmentGlyph):
            s = el.glyphs[0]
            yb = int(round(s.p0[1] * 100.0))
            xa, xb = min(s.p0[0], s.p1[0]), max(s.p0[0], s.p1[0])
            rows.setdefault(yb, []).append((xa, xb))
    return rows


def _covered_by_group_fill(
    x0: float, x1: float, y: float, row_map: Dict[int, List[Tuple[float, float]]], tol: float = 0.08
) -> bool:
    """Return True if horizontal slice `[x0, x1]` overlaps an intended `Group elem` fill stroke."""
    yb = int(round(y * 100.0))
    xm = 0.5 * (x0 + x1)
    for dy in (0, -1, 1):
        for xa, xb in row_map.get(yb + dy, ()):
            if (xa - tol) <= xm <= (xb + tol):
                return True
    return False


def simulate_document(
    doc: ChfDocument,
    controller: str = "sp1_v9",
    scan_speed: float = 400.0,
    cut_speed: float = 40.0,
    rapid_speed: float = 500.0,
    pierce_time_s: float = 0.20,
) -> SimulationResult:
    """Simulate true machine execution of `doc` under `controller` (`sp1_v9` or `beta_v7`).

    Crucially, scan laser firing follows ONLY `####Path:1` + `<PWM Control>` toggles (never the
    visual `Group elem` overlay), so inverted or misaligned PWM tables expose real overscan burns.
    """
    if controller not in ("sp1_v9", "beta_v7"):
        raise ValueError(f"Unsupported controller mode {controller!r}; expected 'sp1_v9' or 'beta_v7'")

    moves: List[SimMove] = []
    diag = SimDiagnostics(controller_mode=controller)

    hx, hy = 0.0, 0.0
    travel_xs: List[float] = []
    travel_ys: List[float] = []
    part_xs: List[float] = []
    part_ys: List[float] = []

    saw_cut = False
    saw_outer_cut = False
    scan_idx = 0

    def add_rapid(tx: float, ty: float, layer: int, g_idx: int) -> None:
        nonlocal hx, hy
        dist = math.hypot(tx - hx, ty - hy)
        if dist > 1e-4:
            dur = dist / max(1e-3, rapid_speed)
            moves.append(
                SimMove(
                    kind="rapid",
                    x0=hx,
                    y0=hy,
                    x1=tx,
                    y1=ty,
                    beam_on=False,
                    layer=layer,
                    graph_idx=g_idx,
                    is_overscan_or_turn=False,
                    duration_s=dur,
                    length_mm=dist,
                )
            )
            diag.rapid_mm += dist
            diag.rapid_time_s += dur
            travel_xs.extend([hx, tx])
            travel_ys.extend([hy, ty])
            hx, hy = tx, ty

    def emit_vector_contour(c: ContourGraph, g_idx: int) -> None:
        nonlocal hx, hy, saw_cut, saw_outer_cut
        if c.layer == 0:
            saw_cut = True
            if c.contour_flag == 1:
                saw_outer_cut = True
            elif c.contour_flag == 2 and saw_outer_cut:
                diag.outer_before_inner = True
                diag.warnings.append(
                    f"Graph #{g_idx}: Inner cut (flag=2) executes AFTER outer perimeter (flag=1)."
                )

        # Sample contour polyline segments
        segs: List[Tuple[Point2D, Point2D]] = []
        for gly in c.glyphs:
            _, pts = glyph_length_and_points(gly, spline_steps=14)
            for k in range(len(pts) - 1):
                segs.append((pts[k], pts[k + 1]))
        if not segs:
            return

        sx, sy = segs[0][0]
        if math.hypot(sx - hx, sy - hy) > 0.02:
            add_rapid(sx, sy, c.layer, g_idx)
            if pierce_time_s > 0:
                moves.append(
                    SimMove(
                        kind="pierce",
                        x0=hx,
                        y0=hy,
                        x1=hx,
                        y1=hy,
                        beam_on=True,
                        layer=c.layer,
                        graph_idx=g_idx,
                        is_overscan_or_turn=False,
                        duration_s=pierce_time_s,
                        length_mm=0.0,
                    )
                )
                diag.pierce_count += 1
                diag.pierce_time_s += pierce_time_s

        speed = scan_speed if c.layer != 0 else cut_speed
        kind = "cut" if c.layer == 0 else "engrave"
        for p0, p1 in segs:
            length = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            if length < 1e-6:
                continue
            dur = length / max(1e-3, speed)
            moves.append(
                SimMove(
                    kind=kind,
                    x0=p0[0],
                    y0=p0[1],
                    x1=p1[0],
                    y1=p1[1],
                    beam_on=True,
                    layer=c.layer,
                    graph_idx=g_idx,
                    is_overscan_or_turn=False,
                    duration_s=dur,
                    length_mm=length,
                )
            )
            diag.beam_on_mm += length
            if kind == "cut":
                diag.cut_time_s += dur
            else:
                diag.engrave_time_s += dur
            travel_xs.extend([p0[0], p1[0]])
            travel_ys.extend([p0[1], p1[1]])
            part_xs.extend([p0[0], p1[0]])
            part_ys.extend([p0[1], p1[1]])
            hx, hy = p1[0], p1[1]

    for g_idx, g in enumerate(doc.graphs, 1):
        if isinstance(g, ContourGraph):
            emit_vector_contour(g, g_idx)
        elif isinstance(g, GroupGraph):
            for el in g.elements:
                emit_vector_contour(el, g_idx)
        elif isinstance(g, (TextGraph, ContourExGraph)):
            for el in g.group.elements:
                emit_vector_contour(el, g_idx)
        elif isinstance(g, ScanGraph):
            scan_idx += 1
            if saw_cut:
                diag.engrave_after_cut = True
                diag.warnings.append(
                    f"Graph #{g_idx} (Scan #{scan_idx}): Engraving runs AFTER a Layer 0 cut (part could drop/shift)."
                )
            if not g.scan_path.paths:
                diag.issues.append(f"Graph #{g_idx} (Scan #{scan_idx}): Missing <Scan path>.")
                continue

            sp = g.scan_path.paths[0]
            pwms = sp.crafts.pwm.toggles
            m_elems = len(g.group.elements)
            row_map = _build_row_intervals(g.group)

            # Determine initial beam state STRICTLY from hardware controller behavior:
            # SP1 (v9 controller) ALWAYS starts PWM OFF at s=0.0 regardless of file contents!
            # Beta (v7 controller) starts ON for (2*M - 2) files or OFF for 2*M files.
            if controller == "sp1_v9":
                start_on = False
            else:
                start_on = (len(pwms) == 2 * m_elems - 2) if m_elems > 0 else False

            # Precompute true path cumulative length for exact fractional alignment
            raw_items: List[Tuple[str, float, float, object]] = []
            cum_total = 0.0
            for gly in sp.glyphs:
                if isinstance(gly, SegmentGlyph):
                    length = math.hypot(gly.p1[0] - gly.p0[0], gly.p1[1] - gly.p0[1])
                    raw_items.append(("seg", cum_total, cum_total + length, gly))
                    cum_total += length
                elif isinstance(gly, SplineGlyph):
                    length = bspline_length(gly.control_points, gly.knots, steps=14)
                    raw_items.append(("spline", cum_total, cum_total + length, gly))
                    cum_total += length

            if not raw_items:
                continue

            norm_len = sp.total_length if abs(cum_total - sp.total_length) < 0.02 else cum_total

            # Rapid to true start point of ####Path:1
            first_gly = raw_items[0][3]
            if isinstance(first_gly, SegmentGlyph):
                add_rapid(first_gly.p0[0], first_gly.p0[1], g.layer, g_idx)
            elif isinstance(first_gly, SplineGlyph) and first_gly.control_points:
                add_rapid(first_gly.control_points[0][0], first_gly.control_points[0][1], g.layer, g_idx)

            expected_fill_total_mm = sum(el.total_length for el in g.group.elements)
            matched_fill_on_mm = 0.0
            scan_danger_mm = 0.0
            scan_turn_burns = 0

            for kind_tag, c0, c1, gly in raw_items:
                total_seg_len = c1 - c0
                if total_seg_len < 1e-8:
                    continue

                if kind_tag == "seg":
                    assert isinstance(gly, SegmentGlyph)
                    slices = _split_interval_by_pwms(c0, c1, norm_len, pwms, start_on)
                    dx = gly.p1[0] - gly.p0[0]
                    dy = gly.p1[1] - gly.p0[1]
                    for sc0, sc1, is_on in slices:
                        t0 = (sc0 - c0) / total_seg_len
                        t1 = (sc1 - c0) / total_seg_len
                        sx0 = gly.p0[0] + dx * t0
                        sy0 = gly.p0[1] + dy * t0
                        sx1 = gly.p0[0] + dx * t1
                        sy1 = gly.p0[1] + dy * t1
                        slen = sc1 - sc0
                        dur = slen / max(1e-3, scan_speed)
                        covered = _covered_by_group_fill(sx0, sx1, sy0, row_map)

                        if is_on:
                            if covered:
                                move_kind = "engrave"
                                matched_fill_on_mm += slen
                                is_over = False
                            else:
                                # Firing outside any intended cyan fill segment!
                                move_kind = "danger_burn" if slen > 0.04 else "engrave"
                                if slen > 0.04:
                                    scan_danger_mm += slen
                                is_over = True
                            diag.beam_on_mm += slen
                            part_xs.extend([sx0, sx1])
                            part_ys.extend([sy0, sy1])
                        else:
                            move_kind = "scan_off"
                            is_over = not covered
                            diag.beam_off_scan_mm += slen

                        moves.append(
                            SimMove(
                                kind=move_kind,
                                x0=sx0,
                                y0=sy0,
                                x1=sx1,
                                y1=sy1,
                                beam_on=is_on,
                                layer=g.layer,
                                graph_idx=g_idx,
                                is_overscan_or_turn=is_over,
                                duration_s=dur,
                                length_mm=slen,
                            )
                        )
                        diag.engrave_time_s += dur
                        travel_xs.extend([sx0, sx1])
                        travel_ys.extend([sy0, sy1])
                        hx, hy = sx1, sy1

                else:
                    assert isinstance(gly, SplineGlyph)
                    pts = bspline_sample(gly.control_points, gly.knots, steps=14)
                    # Evaluate beam state across spline steps
                    f_mid = (0.5 * (c0 + c1)) / norm_len if norm_len > 0 else 0.0
                    k_mid = bisect_right(pwms, f_mid) if pwms else 0
                    is_on = (start_on ^ ((k_mid % 2) == 1)) if pwms else False
                    if is_on:
                        scan_turn_burns += 1
                        scan_danger_mm += total_seg_len
                        diag.beam_on_mm += total_seg_len
                        move_kind = "danger_burn"
                    else:
                        diag.beam_off_scan_mm += total_seg_len
                        move_kind = "scan_turn"

                    for i in range(len(pts) - 1):
                        p0, p1 = pts[i], pts[i + 1]
                        slen = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
                        dur = slen / max(1e-3, scan_speed)
                        moves.append(
                            SimMove(
                                kind=move_kind,
                                x0=p0[0],
                                y0=p0[1],
                                x1=p1[0],
                                y1=p1[1],
                                beam_on=is_on,
                                layer=g.layer,
                                graph_idx=g_idx,
                                is_overscan_or_turn=True,
                                duration_s=dur,
                                length_mm=slen,
                            )
                        )
                        diag.engrave_time_s += dur
                        travel_xs.extend([p0[0], p1[0]])
                        travel_ys.extend([p0[1], p1[1]])
                        if is_on:
                            part_xs.extend([p0[0], p1[0]])
                            part_ys.extend([p0[1], p1[1]])
                        hx, hy = p1[0], p1[1]

            diag.danger_burn_mm += scan_danger_mm
            diag.turnaround_burn_count += scan_turn_burns

            fill_coverage = (
                matched_fill_on_mm / expected_fill_total_mm if expected_fill_total_mm > 0.1 else 1.0
            )
            if scan_turn_burns > 0 or scan_danger_mm > 1.0 or fill_coverage < 0.70:
                diag.polarity_inverted = True
                diag.verdict = "DANGER"
                diag.issues.append(
                    f"Graph #{g_idx} (Scan #{scan_idx}): INVERTED / MISALIGNED PWM under '{controller}' "
                    f"({scan_danger_mm:.1f} mm burned across overscan/gaps, {scan_turn_burns} turnaround burns, "
                    f"only {fill_coverage*100:.0f}% of text stroked)."
                )

    diag.total_time_s = diag.engrave_time_s + diag.cut_time_s + diag.rapid_time_s + diag.pierce_time_s
    if travel_xs:
        diag.travel_bbox = (min(travel_xs), min(travel_ys), max(travel_xs), max(travel_ys))
        if diag.travel_bbox[0] < 0.0 or diag.travel_bbox[1] < 0.0:
            diag.warnings.append(
                f"Overscan head travel reaches negative coordinates X={diag.travel_bbox[0]:.1f} mm, Y={diag.travel_bbox[1]:.1f} mm (verify bed home/soft-limits or part origin)."
            )
    if part_xs:
        diag.part_bbox = (min(part_xs), min(part_ys), max(part_xs), max(part_ys))

    return SimulationResult(moves=moves, diagnostics=diag)


def _find_web_template() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, "web", "index.html"),
        os.path.abspath(os.path.join(here, "..", "..", "docs", "index.html")),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    raise FileNotFoundError("Could not locate web/index.html simulator template.")


def render_simulator_html(
    chf_text: Optional[str] = None,
    filename: str = "",
    controller: str = "sp1_v9",
) -> str:
    """Return a standalone zero-dependency HTML simulator, optionally pre-loaded with a `.chf` file."""
    tpl_path = _find_web_template()
    with open(tpl_path, "r", encoding="utf-8") as f:
        html_src = f.read()

    if chf_text is None:
        return html_src

    payload = json.dumps({"filename": filename, "text": chf_text, "controller": controller})
    # Prevent closing </script> tags inside JSON payload from breaking inline HTML
    safe_payload = payload.replace("</", "<\\/")
    inject = f"<script>window.__INITIAL_CHF__ = {safe_payload};</script>\n</head>"
    if "</head>" not in html_src:
        raise ValueError("Simulator template is missing </head>")
    return html_src.replace("</head>", inject, 1)
