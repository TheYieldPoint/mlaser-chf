---
name: mlaser-chf
description: Reverse-engineered specification, parser, validator, SVG previewer, and DXF-to-CHF generator for Gweike mLaser / NexCut `.chf` (`scFlie`) laser cutting and engraving files. Use whenever working with `.chf` files, debugging inverted linear-fill scan PWM modulation (burning across gray overscan lines), converting DXFs into ready-to-run mLaser Layer 6 engraving + Layer 0 cut jobs, or migrating v7 `.chf` files to v9.
---

# mLaser / NexCut `.chf` (`scFlie`) Skill

Use the `mlaser-chf` Python package/CLI (and [`../../SPEC.md`](../../SPEC.md)) whenever creating, inspecting, validating, previewing, or converting `.chf` files for Gweike M-series / NexCut fiber & hybrid laser controllers.

## Critical Format Rules (Never Violate These)

1. **Always target `scFlie` version `9` for modern mLaser (SP1) unless legacy v7 is explicitly requested:**
   - **v9 (`<PWM Control>` mode `3`):** `Gly 1` of `####Path:1` MUST be a `60.0 mm` lead-in at **PWM = 0 (OFF)**, followed by `2 * M` strictly monotonic normalized distance toggles (`0 < frac_i < 1`, even indices = **ON**, odd indices = **OFF**), followed by a `60.0 mm` lead-out at **PWM = 0 (OFF)**, and a trailing `'4'` line right before `<End Scan path>`.
   - **v7 (older Beta):** No initial/final `60 mm` lead-in/out; starts directly on letter stroke 1 (`t = 0.0` = ON) with `2 * M - 2` toggles.
   - **Never mix them:** Omitting the `60 mm` PWM-0 lead-in on a v9 machine shifts every toggle by 1 index, turning the laser **OFF over text** and **ON across every gray overscan bar**.

2. **Safe Machine Cut Ordering:**
   - Place **Engraving / Linear Fill** (`gtype = 11`, `layer = 6`) **first** while the sheet is flat and rigid.
   - Place **Inner Cuts** (`gtype = 8`, `layer = 0`, `contour_flag = 2`) **second**.
   - Place the **Outer Perimeter Cut** (`gtype = 8`, `layer = 0`, `contour_flag = 1`) **last**.

3. **Closed Contours & Sliver Filtering:**
   - Linear-fill scanline slicing (`dy = 0.10 mm`) should merge tiny intra-row gaps `< 0.03 mm` and skip tiny segments `< 0.03 mm` so adjacent `frac` values rounded to 6 decimal places never collide (`prev < cur`).

## CLI Workflows

```bash
# Inspect summary (version, graph types, layers, PWM toggle count, bounding box)
mlaser-chf inspect job.chf

# Simulate hardware beam firing (SAFE vs DANGER overscan burn verdict + standalone HTML)
mlaser-chf simulate job.chf --controller sp1_v9 -o job_sim.html

# Validate geometry, B-spline lengths, lead-in/out, and 2*M PWM ON/OFF parity
mlaser-chf validate job.chf

# Render dark-theme SVG preview (Cyan = PWM ON, Gray = PWM OFF overscan, Green = Cut)
mlaser-chf preview job.chf -o preview.svg

# Convert clean closed DXF into ready-to-run scFlie v9 .chf (Layer 6 fill + Layer 0 cuts)
mlaser-chf dxf2chf input.dxf -o output.chf --cut-layer CUT --fill-layer ETCH

# Migrate legacy v7 .chf to safe v9 scan framing
mlaser-chf migrate old_v7.chf -o fixed_v9.chf --version 9
```

## Python API Quick Reference

```python
from mlaser_chf import (
    parse_chf_file,
    write_chf_file,
    validate_document,
    render_svg,
    build_linear_fill_scan,
    build_circle_contour,
    build_polyline_contour,
    migrate_scan_version,
)
```

- See [`../../SPEC.md`](../../SPEC.md) for the complete line-by-line format grammar (`gtype` `8..12`, primitive `gly_type` `1..7`, `<Crafts>`, cubic B-spline turnaround knots, and `<Vision Feature>` tags).
