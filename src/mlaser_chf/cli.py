"""Command-line interface for `mlaser-chf`."""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from collections import Counter
from typing import List, Optional

from .dxf_convert import dxf_to_chf
from .model import ContourExGraph, ContourGraph, GroupGraph, ScanGraph, TextGraph
from .parser import parse_chf_file
from .preview import _collect_doc_bounds, render_svg
from .simulator import render_simulator_html, simulate_document
from .validate import validate_document
from .writer import migrate_scan_version, write_chf_file


def _cmd_inspect(args: argparse.Namespace) -> int:
    doc = parse_chf_file(args.input)
    report = validate_document(doc)
    bmin_x, bmin_y, bmax_x, bmax_y = _collect_doc_bounds(doc)

    gtype_counts = Counter(g.gtype for g in doc.graphs)
    layer_counts = Counter(
        g.layer if hasattr(g, "layer") else -1 for g in doc.graphs
    )

    print(f"File:        {args.input}")
    print(f"Format:      scFlie v{doc.version}")
    print(f"Graphs:      {len(doc.graphs)}  (gtypes={dict(gtype_counts)}, layers={dict(layer_counts)})")
    print(f"Bounds (mm): X=[{bmin_x:.3f}, {bmax_x:.3f}]  Y=[{bmin_y:.3f}, {bmax_y:.3f}]")
    if doc.vision_ids:
        print(f"Vision IDs:  {doc.vision_ids}")

    scans = [g for g in doc.graphs if isinstance(g, ScanGraph)]
    for i, s in enumerate(scans, 1):
        m = len(s.group.elements)
        toggles = len(s.scan_path.paths[0].crafts.pwm.toggles) if s.scan_path.paths else 0
        tot = s.scan_path.paths[0].total_length if s.scan_path.paths else 0.0
        print(
            f"  Scan #{i}: layer={s.layer}  group_elems={m}  pwm_toggles={toggles}  "
            f"path_len={tot:.2f} mm  scan_mode={s.scan_path.scan_mode}"
        )

    print(f"Validation:  {'PASS' if report.ok else 'FAIL'} ({len(report.errors)} errors, {len(report.warnings)} warnings)")
    for w in report.warnings[:10]:
        print(f"  WARN:  {w}")
    for e in report.errors[:10]:
        print(f"  ERROR: {e}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    doc = parse_chf_file(args.input)
    report = validate_document(doc)
    for w in report.warnings:
        print(f"WARNING: {w}", file=sys.stderr)
    for e in report.errors:
        print(f"ERROR:   {e}", file=sys.stderr)
    if report.ok:
        print(f"PASS: {args.input} (scFlie v{doc.version}, {len(doc.graphs)} graphs, 0 errors)")
        return 0
    print(f"FAIL: {args.input} ({len(report.errors)} errors)", file=sys.stderr)
    return 1


def _cmd_preview(args: argparse.Namespace) -> int:
    doc = parse_chf_file(args.input)
    svg = render_svg(doc, width_px=args.width, padding_mm=args.padding)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Wrote SVG preview: {args.output}")
    return 0


def _cmd_dxf2chf(args: argparse.Namespace) -> int:
    doc = dxf_to_chf(
        args.input,
        cut_layers=args.cut_layer,
        fill_layers=args.fill_layer,
        cut_layer_idx=args.cut_layer_idx,
        fill_layer_idx=args.fill_layer_idx,
        line_spacing=args.spacing,
        overscan=args.overscan,
        offset=(args.offset_x, args.offset_y),
        version=args.version,
    )
    report = validate_document(doc)
    if not report.ok:
        for e in report.errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    write_chf_file(doc, args.output)
    print(f"Wrote scFlie v{doc.version} CHF ({len(doc.graphs)} graphs): {args.output}")
    return 0


def _cmd_migrate(args: argparse.Namespace) -> int:
    doc = parse_chf_file(args.input)
    migrated = migrate_scan_version(doc, target_version=args.version, overscan=args.overscan)
    report = validate_document(migrated)
    if not report.ok:
        for e in report.errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    write_chf_file(migrated, args.output)
    print(
        f"Migrated {args.input} (v{doc.version}) -> {args.output} (scFlie v{migrated.version}, 0 errors)"
    )
    return 0


def _cmd_simulate(args: argparse.Namespace) -> int:
    with open(args.input, "r", encoding="utf-8", errors="replace") as f:
        raw_text = f.read()
    from .parser import parse_chf_text

    doc = parse_chf_text(raw_text)
    res = simulate_document(
        doc,
        controller=args.controller,
        scan_speed=args.scan_speed,
        cut_speed=args.cut_speed,
        rapid_speed=args.rapid_speed,
        pierce_time_s=args.pierce_ms / 1000.0,
    )
    d = res.diagnostics
    print(f"Simulator ({d.controller_mode}): {args.input} (scFlie v{doc.version}, {len(doc.graphs)} graphs)")
    print(f"  Verdict:           {d.verdict}")
    print(f"  Est. Total Time:   {d.total_time_s:.2f} s  (engrave {d.engrave_time_s:.2f}s, cut {d.cut_time_s:.2f}s, pierce {d.pierce_time_s:.2f}s, rapid {d.rapid_time_s:.2f}s)")
    print(f"  Beam-ON Travel:    {d.beam_on_mm:.2f} mm  | Pierces: {d.pierce_count}")
    print(f"  PWM-OFF Overscan:  {d.beam_off_scan_mm:.2f} mm | Rapid: {d.rapid_mm:.2f} mm")
    print(f"  Danger Burn:       {d.danger_burn_mm:.2f} mm | Turnaround Burns: {d.turnaround_burn_count}")
    print(f"  Part Bounds (ON):  X=[{d.part_bbox[0]:.2f}, {d.part_bbox[2]:.2f}] Y=[{d.part_bbox[1]:.2f}, {d.part_bbox[3]:.2f}] mm")
    print(f"  Head Bounds (All): X=[{d.travel_bbox[0]:.2f}, {d.travel_bbox[2]:.2f}] Y=[{d.travel_bbox[1]:.2f}, {d.travel_bbox[3]:.2f}] mm")
    for w in d.warnings:
        print(f"  WARN:  {w}")
    for err in d.issues:
        print(f"  ISSUE: {err}", file=sys.stderr)

    if args.output:
        html_out = render_simulator_html(
            chf_text=raw_text,
            filename=os.path.basename(args.input),
            controller=args.controller,
        )
        with open(args.output, "w", encoding="utf-8") as hf:
            hf.write(html_out)
        print(f"Wrote interactive HTML simulator: {args.output}")
        if args.open:
            webbrowser.open(f"file:///{os.path.abspath(args.output).replace(os.sep, '/')}")

    return 0 if d.verdict == "SAFE" else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mlaser-chf",
        description="Inspect, validate, preview, convert, and migrate Gweike mLaser / NexCut .chf files.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Print structure, layers, bounds, and scan stats")
    p_ins.add_argument("input", help="Path to .chf file")
    p_ins.set_defaults(func=_cmd_inspect)

    p_val = sub.add_parser("validate", help="Validate continuity, bounds, and PWM polarity")
    p_val.add_argument("input", help="Path to .chf file")
    p_val.set_defaults(func=_cmd_validate)

    p_pre = sub.add_parser("preview", help="Render dark-theme SVG preview")
    p_pre.add_argument("input", help="Path to .chf file")
    p_pre.add_argument("-o", "--output", required=True, help="Output .svg path")
    p_pre.add_argument("--width", type=int, default=1200, help="SVG width in pixels (default 1200)")
    p_pre.add_argument("--padding", type=float, default=5.0, help="Margin around bounds in mm")
    p_pre.set_defaults(func=_cmd_preview)

    p_dxf = sub.add_parser("dxf2chf", help="Convert DXF (CUT + ETCH layers) to scFlie v9 .chf")
    p_dxf.add_argument("input", help="Input .dxf path")
    p_dxf.add_argument("-o", "--output", required=True, help="Output .chf path")
    p_dxf.add_argument("--cut-layer", action="append", default=["CUT", "0"], help="DXF cut layer name")
    p_dxf.add_argument("--fill-layer", action="append", default=["ETCH", "ENGRAVE", "FILL"], help="DXF fill layer name")
    p_dxf.add_argument("--cut-layer-idx", type=int, default=0, help="mLaser layer index for cuts (default 0)")
    p_dxf.add_argument("--fill-layer-idx", type=int, default=6, help="mLaser layer index for fill (default 6)")
    p_dxf.add_argument("--spacing", type=float, default=0.10, help="Linear fill hatch pitch in mm (default 0.10)")
    p_dxf.add_argument("--overscan", type=float, default=60.0, help="Scan overscan / lead-in in mm (default 60.0)")
    p_dxf.add_argument("--offset-x", type=float, default=10.0, help="X translation offset in mm (default 10.0)")
    p_dxf.add_argument("--offset-y", type=float, default=10.0, help="Y translation offset in mm (default 10.0)")
    p_dxf.add_argument("--version", type=int, default=9, choices=[7, 9], help="Target scFlie version (default 9)")
    p_dxf.set_defaults(func=_cmd_dxf2chf)

    p_mig = sub.add_parser("migrate", help="Migrate .chf between scFlie v7 and v9")
    p_mig.add_argument("input", help="Input .chf path")
    p_mig.add_argument("-o", "--output", required=True, help="Output .chf path")
    p_mig.add_argument("--version", type=int, default=9, choices=[7, 9], help="Target scFlie version (default 9)")
    p_mig.add_argument("--overscan", type=float, default=60.0, help="Overscan distance in mm (default 60.0)")
    p_mig.set_defaults(func=_cmd_migrate)

    p_sim = sub.add_parser("simulate", help="Simulate hardware beam firing (detect overscan burns & export HTML)")
    p_sim.add_argument("input", help="Input .chf path")
    p_sim.add_argument("--controller", default="sp1_v9", choices=["sp1_v9", "beta_v7"], help="Target controller firmware behavior (default sp1_v9)")
    p_sim.add_argument("--scan-speed", type=float, default=400.0, help="Engrave scan speed in mm/s (default 400)")
    p_sim.add_argument("--cut-speed", type=float, default=40.0, help="Cut speed in mm/s (default 40)")
    p_sim.add_argument("--rapid-speed", type=float, default=500.0, help="Rapid speed in mm/s (default 500)")
    p_sim.add_argument("--pierce-ms", type=float, default=200.0, help="Pierce delay per cut in ms (default 200)")
    p_sim.add_argument("-o", "--output", help="Optional self-contained interactive .html simulator output path")
    p_sim.add_argument("--open", action="store_true", help="Open generated HTML simulator in default browser")
    p_sim.set_defaults(func=_cmd_simulate)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
