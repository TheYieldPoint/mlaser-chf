"""Unit tests for mlaser_chf specification coverage, round-trip I/O, PWM safety, and DXF conversion."""

from __future__ import annotations

import math
import os
import tempfile
import unittest

from mlaser_chf import (
    ArcGlyph,
    BSPLINE_TURNAROUND_KNOTS,
    ChfDocument,
    CircleGlyph,
    ContourExGraph,
    ContourGraph,
    ContourLinkInfo,
    EllipseArcGlyph,
    GroupGraph,
    LwPolylineGlyph,
    PointGlyph,
    PolyVertex,
    SegmentGlyph,
    SplineGlyph,
    TextGraph,
    TextPara,
    build_circle_contour,
    build_linear_fill_scan,
    build_polyline_contour,
    dxf_to_chf,
    migrate_scan_version,
    parse_chf_text,
    render_simulator_html,
    render_svg,
    simulate_document,
    validate_document,
    write_chf_text,
)


class TestMlaserChf(unittest.TestCase):
    def test_all_7_primitives_round_trip(self) -> None:
        contour = ContourGraph(
            tolerance=0.01,
            total_length=42.0,
            bbox_min=(0.0, 0.0),
            bbox_max=(20.0, 20.0),
            start_pt=(0.0, 0.0),
            end_pt=(10.0, 10.0),
            glyphs=[
                PointGlyph(pt=(1.0, 2.0)),
                SegmentGlyph(p0=(0.0, 0.0), p1=(10.0, 0.0), sub_segments=[((0.0, 0.0), (5.0, 0.0))]),
                ArcGlyph(center=(5.0, 5.0), radius=3.0, start_angle=0.0, end_angle=math.pi),
                CircleGlyph(center=(10.0, 10.0), radius=4.0),
                EllipseArcGlyph(
                    center=(8.0, 8.0),
                    major_endpoint=(12.0, 8.0),
                    minor_ratio=0.5,
                    start_angle=0.0,
                    end_angle=2.0 * math.pi,
                ),
                LwPolylineGlyph(
                    closed=True,
                    vertices=[
                        PolyVertex((0.0, 0.0), 0.0),
                        PolyVertex((10.0, 0.0), math.tan(math.pi / 8.0)),
                        PolyVertex((10.0, 10.0), 0.0),
                    ],
                ),
                SplineGlyph(
                    control_points=[(0.0, 0.0), (1.0, 0.0), (3.0, 0.0), (3.5, 0.1), (1.5, 0.1), (0.5, 0.1)],
                    knots=list(BSPLINE_TURNAROUND_KNOTS),
                    reserved_a=12,
                    reserved_b=34,
                ),
            ],
            layer=0,
            contour_flag=2,
        )
        doc = ChfDocument(version=9, graphs=[contour], vision_ids=[101, 202])
        raw = write_chf_text(doc)
        self.assertIn("\r\n", raw)
        parsed = parse_chf_text(raw)
        self.assertEqual(parsed.version, 9)
        self.assertEqual(parsed.vision_ids, [101, 202])
        c2 = parsed.graphs[0]
        self.assertIsInstance(c2, ContourGraph)
        assert isinstance(c2, ContourGraph)
        self.assertEqual(len(c2.glyphs), 7)
        self.assertIsInstance(c2.glyphs[0], PointGlyph)
        self.assertIsInstance(c2.glyphs[1], SegmentGlyph)
        assert isinstance(c2.glyphs[1], SegmentGlyph)
        self.assertEqual(len(c2.glyphs[1].sub_segments), 1)
        self.assertIsInstance(c2.glyphs[2], ArcGlyph)
        self.assertIsInstance(c2.glyphs[3], CircleGlyph)
        self.assertIsInstance(c2.glyphs[4], EllipseArcGlyph)
        self.assertIsInstance(c2.glyphs[5], LwPolylineGlyph)
        self.assertIsInstance(c2.glyphs[6], SplineGlyph)

    def test_all_5_graph_types_round_trip(self) -> None:
        seg_c = build_polyline_contour([(0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (5.0, 5.0, 0.0)], closed=True)
        grp = GroupGraph(
            bbox_min=(0.0, 0.0),
            bbox_max=(5.0, 5.0),
            start_pt=(0.0, 0.0),
            end_pt=(0.0, 0.0),
            elements=[seg_c],
            layer=0,
            group_flag=1,
        )
        txt = TextGraph(
            anchor=(1.0, 2.0),
            width=10.0,
            height=4.0,
            angle=0.0,
            text="TEST",
            para=TextPara(font_name="Arial Black", char_spacing=0.1, line_spacing=1.2, scale_ratio=1.0),
            group=grp,
        )
        scan = build_linear_fill_scan([[(10.0, 10.0), (20.0, 10.0), (20.0, 12.0), (10.0, 12.0)]], version=9)
        ex = ContourExGraph(
            group=grp,
            links=[ContourLinkInfo(int_a=1, int_b=2, values=(0.5, 1.0, 1.5, 2.0), pt_a=(0.0, 0.0), pt_b=(5.0, 0.0))],
        )
        circle = build_circle_contour(30.0, 30.0, 5.0, layer=0, contour_flag=1)
        doc = ChfDocument(version=9, graphs=[scan, grp, txt, ex, circle])
        raw = write_chf_text(doc)
        parsed = parse_chf_text(raw)
        self.assertEqual([g.gtype for g in parsed.graphs], [11, 9, 10, 12, 8])
        assert isinstance(parsed.graphs[2], TextGraph)
        self.assertEqual(parsed.graphs[2].text, "TEST")
        self.assertEqual(parsed.graphs[2].para.font_name, "Arial Black")
        assert isinstance(parsed.graphs[3], ContourExGraph)
        self.assertEqual(len(parsed.graphs[3].links), 1)

    def test_v9_pwm_polarity_and_rejection_of_v7_toggles_in_v9(self) -> None:
        poly = [[(10.0, 10.0), (30.0, 10.0), (30.0, 11.0), (10.0, 11.0)]]
        scan_v9 = build_linear_fill_scan(poly, layer=6, line_spacing=0.10, overscan=60.0, version=9)
        m = len(scan_v9.group.elements)
        self.assertGreater(m, 4)
        self.assertEqual(len(scan_v9.scan_path.paths[0].crafts.pwm.toggles), 2 * m)

        doc_v9 = ChfDocument(version=9, graphs=[scan_v9])
        rep = validate_document(doc_v9)
        self.assertTrue(rep.ok, msg=f"Unexpected errors: {rep.errors}")

        # Inject a v7-style (2*M - 2) scan path into a v9 document: MUST fail validation!
        scan_v7 = build_linear_fill_scan(poly, layer=6, line_spacing=0.10, overscan=60.0, version=7)
        bad_doc = ChfDocument(version=9, graphs=[scan_v7])
        bad_rep = validate_document(bad_doc)
        self.assertFalse(bad_rep.ok)
        self.assertTrue(any("inverted PWM polarity" in err for err in bad_rep.errors))

    def test_v7_to_v9_migration(self) -> None:
        poly = [[(15.0, 20.0), (45.0, 20.0), (45.0, 21.2), (15.0, 21.2)]]
        scan_v7 = build_linear_fill_scan(poly, layer=6, line_spacing=0.10, overscan=60.0, version=7)
        cut = build_circle_contour(30.0, 10.0, 4.0, layer=0, contour_flag=1)
        doc_v7 = ChfDocument(version=7, graphs=[scan_v7, cut])
        self.assertTrue(validate_document(doc_v7).ok)

        doc_v9 = migrate_scan_version(doc_v7, target_version=9, overscan=60.0)
        self.assertEqual(doc_v9.version, 9)
        rep9 = validate_document(doc_v9)
        self.assertTrue(rep9.ok, msg=f"Migration validation errors: {rep9.errors}")
        roundtrip = parse_chf_text(write_chf_text(doc_v9))
        self.assertTrue(validate_document(roundtrip).ok)

    def test_svg_preview_renders_pwm_on_and_off_separately(self) -> None:
        poly = [[(12.0, 12.0), (22.0, 12.0), (22.0, 12.5), (12.0, 12.5)]]
        scan = build_linear_fill_scan(poly, layer=6, line_spacing=0.10, overscan=60.0, version=9)
        cut = build_circle_contour(17.0, 12.25, 8.0, layer=0, contour_flag=1)
        svg = render_svg(ChfDocument(version=9, graphs=[scan, cut]))
        self.assertIn("<svg", svg)
        self.assertIn("#78e1ff", svg)  # PWM ON cyan strokes
        self.assertIn("#58606a", svg)  # PWM OFF gray overscan
        self.assertIn("#1ee12d", svg)  # Layer 0 green cut

    def test_dxf_to_chf_if_ezdxf_installed(self) -> None:
        try:
            import ezdxf  # type: ignore
        except ImportError:
            self.skipTest("ezdxf not installed")

        dxf = ezdxf.new("R2000")
        dxf.layers.add("CUT", color=1)
        dxf.layers.add("ETCH", color=5)
        msp = dxf.modelspace()
        msp.add_lwpolyline([(0, 0), (50, 0), (50, 30), (0, 30)], close=True, dxfattribs={"layer": "CUT"})
        msp.add_circle((25, 10), 4.0, dxfattribs={"layer": "CUT"})
        msp.add_lwpolyline([(10, 20), (40, 20), (40, 24), (10, 24)], close=True, dxfattribs={"layer": "ETCH"})

        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "part.dxf")
            dxf.saveas(p)
            chf_doc = dxf_to_chf(p)
            rep = validate_document(chf_doc)
            self.assertTrue(rep.ok, msg=f"DXF conversion errors: {rep.errors}")
            # Expect 1 ScanGraph first, inner circle (flag=2) second, outer rect (flag=1) last
            self.assertEqual([g.gtype for g in chf_doc.graphs], [11, 8, 8])
            assert isinstance(chf_doc.graphs[1], ContourGraph)
            assert isinstance(chf_doc.graphs[2], ContourGraph)
            self.assertEqual(chf_doc.graphs[1].contour_flag, 2)
            self.assertEqual(chf_doc.graphs[2].contour_flag, 1)

    def test_simulator_catches_inverted_pwm_and_verifies_safe_v9(self) -> None:
        poly = [[(15.0, 20.0), (45.0, 20.0), (45.0, 22.0), (15.0, 22.0)]]
        scan_v9 = build_linear_fill_scan(poly, layer=6, line_spacing=0.10, overscan=60.0, version=9)
        cut = build_circle_contour(30.0, 10.0, 4.0, layer=0, contour_flag=1)

        # Valid v9 job on SP1 controller -> MUST be SAFE with zero overscan/turnaround burns
        res_safe = simulate_document(ChfDocument(version=9, graphs=[scan_v9, cut]), controller="sp1_v9")
        self.assertEqual(res_safe.diagnostics.verdict, "SAFE")
        self.assertFalse(res_safe.diagnostics.polarity_inverted)
        self.assertEqual(res_safe.diagnostics.turnaround_burn_count, 0)
        self.assertLess(res_safe.diagnostics.danger_burn_mm, 0.1)
        self.assertGreater(res_safe.diagnostics.beam_on_mm, 500.0)
        self.assertEqual(res_safe.diagnostics.pierce_count, 1)

        # Legacy v7 (2*M - 2, no lead-in) run on SP1 controller -> MUST catch DANGER inverted burn!
        scan_v7 = build_linear_fill_scan(poly, layer=6, line_spacing=0.10, overscan=60.0, version=7)
        res_bug = simulate_document(ChfDocument(version=7, graphs=[scan_v7, cut]), controller="sp1_v9")
        self.assertEqual(res_bug.diagnostics.verdict, "DANGER")
        self.assertTrue(res_bug.diagnostics.polarity_inverted)
        self.assertGreater(res_bug.diagnostics.turnaround_burn_count, 5)
        self.assertGreater(res_bug.diagnostics.danger_burn_mm, 100.0)

        # Same v7 file run under beta_v7 controller -> SAFE!
        res_beta = simulate_document(ChfDocument(version=7, graphs=[scan_v7, cut]), controller="beta_v7")
        self.assertEqual(res_beta.diagnostics.verdict, "SAFE")
        self.assertEqual(res_beta.diagnostics.turnaround_burn_count, 0)

    def test_render_simulator_html_payload_injection(self) -> None:
        raw = write_chf_text(ChfDocument(version=9, graphs=[build_circle_contour(20.0, 20.0, 5.0)]))
        html_src = render_simulator_html(chf_text=raw, filename="test</script>.chf", controller="sp1_v9")
        self.assertIn("window.__INITIAL_CHF__", html_src)
        self.assertIn("test<\\/script>.chf", html_src)
        self.assertIn("<canvas id=\"simCanvas\">", html_src)

    def test_split_interval_boundary_toggle_flip(self) -> None:
        from mlaser_chf.simulator import _split_interval_by_pwms

        # Toggle lands <= 1e-6 mm past c0 (e.g., due to float rounding at segment boundary)
        pwms = [0.25, 0.50000001, 0.75]
        res = _split_interval_by_pwms(50.0, 75.0, 100.0, pwms, start_on=False)
        self.assertEqual(len(res), 1)
        self.assertFalse(res[0][2])


if __name__ == "__main__":
    unittest.main()
