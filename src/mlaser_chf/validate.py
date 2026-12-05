"""Strict semantic and PWM polarity validator for `.chf` (`scFlie`) documents."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, Set, Tuple

from .geometry import bspline_length
from .model import ChfDocument, ContourGraph, ScanGraph, SegmentGlyph, SplineGlyph


@dataclass
class ValidationReport:
    """Result of validating a `ChfDocument`."""

    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0


def _seg_key(p0: Tuple[float, float], p1: Tuple[float, float]) -> Tuple[float, float, float]:
    return (round(p0[1], 3), round(min(p0[0], p1[0]), 3), round(max(p0[0], p1[0]), 3))


def validate_document(doc: ChfDocument) -> ValidationReport:
    """Validate structural integrity, path continuity, `tot_len`, cut order, and PWM polarity."""
    report = ValidationReport()

    if doc.version not in (7, 8, 9):
        report.warnings.append(f"Uncommon scFlie version {doc.version} (expected 7, 8, or 9).")

    saw_cut = False
    for g_idx, g in enumerate(doc.graphs, 1):
        if isinstance(g, ContourGraph):
            if g.layer == 0:
                saw_cut = True
            if not g.glyphs:
                report.errors.append(f"Graph #{g_idx}: ContourGraph has 0 glyphs.")
            if g.total_length <= 0.0 and g.glyphs:
                report.warnings.append(f"Graph #{g_idx}: ContourGraph total_length <= 0 ({g.total_length}).")

        elif isinstance(g, ScanGraph):
            if saw_cut:
                report.warnings.append(
                    f"Graph #{g_idx}: Scan/engraving graph appears AFTER a Layer 0 cut (risk of part drop before engraving)."
                )
            if not g.scan_path.paths:
                report.errors.append(f"Graph #{g_idx}: ScanGraph has empty <Scan path>.")
                continue

            sp = g.scan_path.paths[0]
            m_elems = len(g.group.elements)
            pwms = sp.crafts.pwm.toggles

            if doc.version >= 9:
                if len(pwms) != 2 * m_elems:
                    report.errors.append(
                        f"Graph #{g_idx}: scFlie v{doc.version} requires 2*M={2*m_elems} PWM toggles, got {len(pwms)} (risk of inverted PWM polarity)."
                    )
            else:
                if len(pwms) not in (2 * m_elems, 2 * m_elems - 2):
                    report.errors.append(
                        f"Graph #{g_idx}: Expected {2*m_elems-2} or {2*m_elems} PWM toggles for M={m_elems}, got {len(pwms)}."
                    )

            is_v9_style = len(pwms) == 2 * m_elems
            # Check strict 6-decimal monotonicity
            for k in range(len(pwms)):
                if not (0.0 < pwms[k] < 1.0):
                    report.errors.append(f"Graph #{g_idx}: PWM[{k}]={pwms[k]} out of (0, 1).")
                    break
                if k > 0 and round(pwms[k - 1], 6) >= round(pwms[k], 6):
                    report.errors.append(
                        f"Graph #{g_idx}: Non-monotonic 6-decimal PWM[{k-1}]={pwms[k-1]:.6f} -> PWM[{k}]={pwms[k]:.6f}."
                    )
                    break

            ge_keys: Set[Tuple[float, float, float]] = set()
            for elem in g.group.elements:
                if elem.glyphs and isinstance(elem.glyphs[0], SegmentGlyph):
                    s = elem.glyphs[0]
                    ge_keys.add(_seg_key(s.p0, s.p1))

            # Precompute exact path cumulative lengths so f_mid is invariant to B-spline quadrature bias
            gly_records: List[Tuple[str, float, float, object]] = []
            cum = 0.0
            prev_end = None
            for s_idx, gly in enumerate(sp.glyphs):
                if isinstance(gly, SegmentGlyph):
                    if prev_end is not None:
                        gap = math.hypot(gly.p0[0] - prev_end[0], gly.p0[1] - prev_end[1])
                        if gap > 0.01:
                            report.errors.append(
                                f"Graph #{g_idx} Scan Gly #{s_idx+1}: path discontinuity {gap:.4f} mm."
                            )
                    length = math.hypot(gly.p1[0] - gly.p0[0], gly.p1[1] - gly.p0[1])
                    gly_records.append(("seg", cum, cum + length, gly))
                    cum += length
                    prev_end = gly.p1
                elif isinstance(gly, SplineGlyph):
                    if prev_end is not None and gly.control_points:
                        gap = math.hypot(gly.control_points[0][0] - prev_end[0], gly.control_points[0][1] - prev_end[1])
                        if gap > 0.01:
                            report.errors.append(
                                f"Graph #{g_idx} Scan Spline #{s_idx+1}: path discontinuity {gap:.4f} mm."
                            )
                    length = bspline_length(gly.control_points, gly.knots, steps=14)
                    gly_records.append(("spline", cum, cum + length, gly))
                    cum += length
                    if gly.control_points:
                        prev_end = gly.control_points[-1]

            norm_len = sp.total_length if abs(cum - sp.total_length) < 0.02 else cum
            on_count = 0
            seg_first_len = None
            seg_first_on = None
            seg_last_len = None
            seg_last_on = None

            def _is_interval_on(c0: float, c1: float, kind: str, gly_obj: object) -> bool:
                if norm_len <= 0 or not pwms:
                    return True
                f0 = c0 / norm_len
                f1 = c1 / norm_len
                f_mid = 0.5 * (f0 + f1)
                toggles = sum(1 for pv in pwms if pv <= f_mid)
                on = (toggles % 2 == 1) if is_v9_style else (toggles % 2 == 0)
                if kind == "seg" and not on and (c1 - c0) < 0.025 and isinstance(gly_obj, SegmentGlyph):
                    if _seg_key(gly_obj.p0, gly_obj.p1) in ge_keys:
                        return True
                return on

            for r_idx, (kind, c0, c1, gly) in enumerate(gly_records):
                length = c1 - c0
                is_on = _is_interval_on(c0, c1, kind, gly)
                if kind == "seg":
                    assert isinstance(gly, SegmentGlyph)
                    if is_on:
                        on_count += 1
                    if r_idx == 0:
                        seg_first_len = length
                        seg_first_on = is_on
                    if r_idx == len(gly_records) - 1:
                        seg_last_len = length
                        seg_last_on = is_on
                    if length > 0.04 and _seg_key(gly.p0, gly.p1) in ge_keys and not is_on:
                        report.errors.append(
                            f"Graph #{g_idx} Scan Gly #{r_idx+1}: cyan letter stroke is PWM OFF (polarity mismatch)."
                        )
                else:
                    if is_on:
                        report.errors.append(
                            f"Graph #{g_idx} Scan Spline #{r_idx+1}: turnaround B-spline is PWM ON instead of OFF."
                        )

            if abs(cum - sp.total_length) > max(0.25, 0.002 * sp.total_length):
                report.errors.append(
                    f"Graph #{g_idx}: <Scan path> total_length={sp.total_length:.3f} vs computed={cum:.3f} mm."
                )

            if on_count != m_elems and m_elems > 0:
                if abs(on_count - m_elems) <= 2 and any((c1 - c0) < 0.03 for k, c0, c1, _ in gly_records if k == "seg"):
                    report.warnings.append(
                        f"Graph #{g_idx}: {m_elems - on_count} micro-sliver(s) < 0.03 mm fell below 6-decimal PWM resolution."
                    )
                else:
                    report.errors.append(
                        f"Graph #{g_idx}: PWM-ON segment count ({on_count}) != group element count ({m_elems})."
                    )

            if is_v9_style:
                if seg_first_on is not False or (seg_first_len is not None and seg_first_len < 1.0):
                    report.errors.append(
                        f"Graph #{g_idx}: v9 scan path must start with a PWM-0 lead-in segment (got on={seg_first_on}, len={seg_first_len})."
                    )
                if seg_last_on is not False or (seg_last_len is not None and seg_last_len < 1.0):
                    report.errors.append(
                        f"Graph #{g_idx}: v9 scan path must end with a PWM-0 lead-out segment (got on={seg_last_on}, len={seg_last_len})."
                    )

    return report
