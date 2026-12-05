# `scFlie` / mLaser `.chf` File Format Specification (v7 - v9)

The `.chf` file format used by **Gweike mLaser / NexCut** (such as Gweike M3 / CF1390 controllers running mLaser Beta `v0.0.1.13` through `v0.0.1.51 SP1`) is a plain-text, line-delimited serialization format with CRLF (`\r\n`) line endings and a magic header spelled `scFlie`.

This specification documents the complete binary-verified structure across format versions `7`, `8`, and `9`.

---

## 1. File Container & Versioning

- **Encoding:** UTF-8 / ASCII text
- **Line endings:** CRLF (`\r\n`)
- **Points:** Comma-separated floats formatted as `x,y` (millimeters), typically 6 decimal places (`%.6f`).
- **Process parameters:** Stored *outside* the `.chf` file in NexCut's `LayerPara.xml` (`<PLayerParam1>` .. `<PLayerParam11>`). Each graph in `.chf` only stores a 0-based `layer_index` and contour/craft metadata.

### Top-Level Structure

```text
scFlie
<version: int>                 # 7 (Beta), 8 (+Vision Feature), 9 (SP1)
<Begin Graphs>
<N: int>                       # Number of top-level graphs
####graph NO:1
  <gtype: int>                 # 8, 9, 10, 11, or 12
  ...
####graph NO:N
  ...
<End Graphs>
[<Begin Vision>]               # Present when version >= 8
  <vision_count: int>          # Usually 0
  <vision_ids...>              # vision_count integers (only if count > 0)
[<End Vision>]                 # Present when version >= 8
<footer_bool: int>             # 0
<footer_double: float>         # 0.0
<footer_pt_a: x,y>             # 0.000000,0.000000
<footer_pt_b: x,y>             # 0.000000,0.000000
eof
```

> **Optional Nesting Extension:** When NexCut saves nesting jobs, `<Begin Parts>`, `<Begin Sheets>`, and `<Begin NestResults>` sections may appear. Standard CAD/laser cut & scan jobs contain `<Begin Graphs>..<End Graphs>`.

---

## 2. Top-Level Graph Types (`gtype`)

Every graph block begins with:
```text
####graph NO:<index>           # 1-based sequential index
<gtype: int>
```

| `gtype` | Class Name | Description |
|---:|---|---|
| `8` | `CGlyContour` | Single contour path (`<Glyphs>` + layer + flag + `<Crafts>`) |
| `9` | `CGlyGroup` | Grouped container of child `CGlyContour` blocks (`####Group elem NO:k`) |
| `10` | `CGlyText` | Vector/font text block (`<Text para>`) wrapping a `CGlyGroup` |
| `11` | `CGlyScan` | Bidirectional linear-fill engraving object (`CGlyGroup` of cyan strokes + `<Scan path>`) |
| `12` | `CGlyContourEx` | `CGlyGroup` extended with link/bridge metadata (`####ContourEx link info:`) |

---

## 3. Contour Block (`CGlyContour`, `gtype = 8`)

`gtype = 8` is the fundamental building block used both as a standalone cut/etch graph and inside every `CGlyGroup` child element and `<Scan path>` child path.

```text
<tolerance: float>             # Default: 0.010000
<Glyphs>
<total_length: float>          # Arc-length sum of all primitives in this contour (mm)
<bbox_min: x,y>
<bbox_max: x,y>
<start_pt: x,y>
<end_pt: x,y>
<K: int>                       # Number of primitive glyphs
####Gly: 1
  <direction_flag: int>        # 1
  <gly_type: int>              # 1..7 (see Section 4)
  ...                          # Primitive-specific fields
####Gly: K
  ...
[<scan_flag: int>]             # Present if version >= 7 (usually 0; 4 inside <Scan path> in v7/v9)
[<micro_count: int>]           # Present if version >= 7 (usually 0; micro_count * (double, bool, bool))
[<Vision Feature>]             # Present if version >= 8
  <vision_enabled: int>        # 0 or 1
[<End Vision Feature>]         # Present if version >= 8
<End Glyphs>
<layer_index: int>             # 0-based index (0 = Green Cut, 6 = Cyan Engraving)
<contour_flag: int>            # 1 = Outer cut, 2 = Inner cut / closed group elem, 3 = Open path
<Crafts>
  <kerf_side: int>             # -1 = none, 0/1 = inner/outer kerf
  <kerf_width: float>          # 0.0
  <PWM Control>
    <pwm_mode: int>            # 1 = constant/standard contour, 3 = distance-fraction raster toggle table
    <pair_count: int>          # Number of (pos, len) pairs (0 for normal scan paths)
    [<pos_i, len_i> ...]       # pair_count pairs of floats
    <toggle_count: int>        # 0 for normal contours; 2*M (v9) or 2*M-2 (v7) for <Scan path>
    <frac_0>                   # Normalized path distance s/total_length in (0.0, 1.0)
    ...
    <frac_{toggle_count-1}>
  <End PWM Control>
  <overcut_len: float>         # 0.0
  <ring_len: float>            # 0.0
  <GuideCurve Para>
    <leadin_type: int>         # 0 = none
    <leadin_angle: float>      # 90.000000
    <leadin_len: float>        # 2.000000
    <leadin_radius: float>     # 1.000000
    <lead_enabled: int>        # 0 or 1
    <leadout_type: int>        # 0 = none
    <leadout_angle: float>     # 90.000000
    <leadout_len: float>       # 2.000000
    <leadout_radius: float>    # 1.000000
  <End GuideCurve Para>
  <coolPos Para>
    <cool_count: int>          # 0
    [<cool_pos_i: float> ...]
  <End coolPos Para>
<End Crafts>
```

> **Note on `<GuideCurve Para>` lead-in flag:** `lead_enabled` (`bool` / `0` or `1`) before `leadout_type` is always serialized (`<GuideCurve Para>` has 9 scalar lines).

---

## 4. Primitive Glyph Types (`gly_type = 1..7`)

Each `####Gly: k` entry inside `<Glyphs>` begins with:
```text
####Gly: <k>
<direction_flag: int>          # Usually 1
<gly_type: int>
```

### Type `1`: Point (`CEditablePoint`)
```text
<pt: x,y>
```

### Type `2`: Line Segment (`CEditableSegment`)
```text
<p0: x,y>
<p1: x,y>
[<sub_count: int>]             # Present if version >= 7; usually 0
[<sub_p0_i: x,y> <sub_p1_i: x,y> ...]  # sub_count sub-segment pairs
```

### Type `3`: Circular Arc (`CEditableArc`)
```text
<center: x,y>
<radius: float>
<start_angle_rad: float>
<end_angle_rad: float>
```

### Type `4`: Full Circle (`CEditableCircle`)
```text
<center: x,y>
<radius: float>
```

### Type `5`: Elliptical Arc (`CEditableEllipsArc`)
```text
<center: x,y>
<major_endpoint: x,y>
<minor_ratio: float>
<start_angle: float>
<end_angle: float>
```

### Type `6`: LWPolyline with Bulge Arcs (`CEditableLwpoly`)
```text
<is_closed: int>               # 1 = closed, 0 = open
<vertex_count: int>
<v0: x,y>
<bulge0: float>                # bulge = tan(sweep_angle / 4.0); 0.0 for straight segment
...
<v{N-1}: x,y>
<bulge{N-1}: float>
```
For a 90-degree counterclockwise corner fillet (such as R3 or R6), `bulge = tan(pi / 8) = 0.414214`.

### Type `7`: Cubic B-Spline (`CEditableSpline`)
```text
<reserved_int_a: int>          # Non-critical header integer (often uninitialized stack value)
<reserved_int_b: int>          # Non-critical header integer
<ctrl_count: int>
<c0: x,y>
...
<c{P-1}: x,y>
<knot_count: int>
<k0: float>
...
<k{Q-1}: float>
```
In `<Scan path>` row turnarounds, mLaser generates a 6-point degree-3 B-spline with the clamped knot vector:
`[0.0, 0.0, 0.0, 0.0, 0.050000, 0.950000, 1.000000, 1.000000, 1.000000, 1.000000]`
and computes its arc length using **14 uniform parameter steps** (`t = 0/14 .. 14/14`).

---

## 5. Composite Graph Types (`9`, `10`, `11`, `12`)

### Group (`CGlyGroup`, `gtype = 9`)
```text
<total_length: float>
<bbox_min: x,y>
<bbox_max: x,y>
<start_pt: x,y>
<end_pt: x,y>
<M: int>                       # Number of group elements
####Group elem NO:1
  <CGlyContour body (without ####graph NO / gtype lines)>
...
####Group elem NO:M
  <CGlyContour body>
<layer_index: int>             # Group layer index
<group_flag: int>              # Usually 1 or 2
```

### Text (`CGlyText`, `gtype = 10`)
```text
<anchor: x,y>
<text_width: float>
<text_height: float>
<angle_rad: float>
<text_content: str>
<Text para>
  <font_name: str>
  <char_spacing: float>
  <line_spacing: float>
  <scale_ratio: float>
<End Text para>
<CGlyGroup body>
```

### ContourEx (`CGlyContourEx`, `gtype = 12`)
```text
<CGlyGroup body>
<link_count: int>
####ContourEx link info:1
  <int_a: int>
  <int_b: int>
  <double_0: float>
  <double_1: float>
  <double_2: float>
  <double_3: float>
  <pt_0: x,y>
  <pt_1: x,y>
```

### Linear Fill Scan (`CGlyScan`, `gtype = 11`)
`CGlyScan` embeds a `CGlyGroup` whose `M` child contours are the individual horizontal cyan fill line segments inside the text/shape, followed immediately by `<Scan path>`:

```text
<CGlyGroup body with M horizontal segment elements>
<Scan path>
  <path_count: int>            # 1
  ####Path:1
    <CGlyContour body with continuous scan trajectory & <PWM Control> mode 3>
  [<scan_mode: int>]           # Present when version >= 9 (always 4)
<End Scan path>
```

---

## 6. Critical Safety Note: `scFlie` v7 vs v9 `<Scan path>` PWM Polarity

When mLaser runs a `<Scan path>` (`<PWM Control>` mode `3`), the laser controller toggles the beam ON/OFF as normalized cumulative distance `s / total_length` crosses each fraction in the list.

Between mLaser Beta (`scFlie` v7) and SP1 (`scFlie` v9), the starting state and overscan lead-in/lead-out changed completely:

| Property | `scFlie` v7 (Older Beta) | `scFlie` v9 (SP1 / Current) |
|---|---|---|
| `Gly 1` of `####Path:1` | First ON stroke inside shape | **60 mm gray lead-in (PWM = 0 / OFF)** |
| Final `Gly` of `####Path:1` | Last ON stroke inside shape | **60 mm gray lead-out (PWM = 0 / OFF)** |
| Laser state at `t = 0.0` | **ON** (first letter stroke) | **OFF** (PWM 0 during lead-in) |
| `<PWM Control>` count | `2 * M - 2` | **`2 * M`** |
| Even PWM indices (`0, 2, ...`) | **OFF** (start of gap/turnaround) | **ON** (start of each cyan stroke) |
| Odd PWM indices (`1, 3, ...`) | **ON** (start of next letter stroke) | **OFF** (end of each cyan stroke) |
| Before `<End Scan path>` | `<End Crafts>` | `<End Crafts>` then **`4`** |

**Why polarity inversion happens:** If a generator writes a v7-style `2*M - 2` scan path without the initial `60 mm` PWM-0 lead-in and runs it on a v9 machine (or labels it v9), every toggle shifts by 1 index: the laser stays **OFF** inside the letters and turns **ON** at full power across every gap, turnaround, and `60 mm` gray overscan bar.

Always generate **`scFlie` v9** with `60 mm` PWM-0 lead-in/lead-out and `2*M` monotonic toggles for modern mLaser controllers, or use `mlaser-chf migrate` to upgrade legacy v7 files.

---

## 7. Standard NexCut / mLaser Layer Mapping (`LayerPara.xml`)

| `layer_index` | `LayerPara.xml` Node | Default UI Color | Typical Role (`ManuType`) |
|---:|---|---|---|
| `0` | `<PLayerParam1>` | Green | Primary Cut (`ManuType=0` or `4`, inner cuts `flag=2` before outer `flag=1`) |
| `1` | `<PLayerParam2>` | Yellow / Alt | Secondary Cut / Mark (`ManuType=1`) |
| `6` | `<PLayerParam7>` | Cyan | Engraving / Linear Fill Scan (`ManuType=1`) |
| `8` | `<PLayerParam9>` | Layer 8 | Engraving / High-freq mark (`ManuType=1`) |
| `10` | `<PLayerParam11>` | Layer 10 | Film / Surface Mark (`ManuType=1`) |

> **Recommended cut order:** Place Layer `6` engraving (`gtype = 11`) **first** while the sheet is rigid and flat, followed by Layer `0` inner holes/slots (`flag = 2`), and the outer perimeter contour (`flag = 1`) **last** so the part cannot drop or shift before cutting completes.
