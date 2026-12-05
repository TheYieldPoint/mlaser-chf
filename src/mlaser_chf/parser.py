"""Line-oriented parser for Gweike mLaser / NexCut `.chf` (`scFlie`) files."""

from __future__ import annotations

from typing import List, Tuple

from .model import (
    ArcGlyph,
    ChfDocument,
    CircleGlyph,
    ContourExGraph,
    ContourGraph,
    ContourLinkInfo,
    CraftsData,
    EllipseArcGlyph,
    GroupGraph,
    GuideCurvePara,
    LwPolylineGlyph,
    MicroJoint,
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
    TextPara,
    TopLevelGraph,
)


class ChfParseError(ValueError):
    """Raised when a `.chf` file violates the `scFlie` structure."""


class _LineCursor:
    def __init__(self, lines: List[str]) -> None:
        self.lines = lines
        self.pos = 0

    def has_next(self) -> bool:
        return self.pos < len(self.lines)

    def peek(self) -> str:
        if self.pos >= len(self.lines):
            raise ChfParseError(f"Unexpected EOF at line {self.pos + 1}")
        return self.lines[self.pos]

    def next_str(self) -> str:
        val = self.peek()
        self.pos += 1
        return val

    def next_int(self) -> int:
        s = self.next_str().strip()
        try:
            return int(s)
        except ValueError as exc:
            raise ChfParseError(f"Expected int at line {self.pos}, got {s!r}") from exc

    def next_float(self) -> float:
        s = self.next_str().strip()
        try:
            return float(s)
        except ValueError as exc:
            raise ChfParseError(f"Expected float at line {self.pos}, got {s!r}") from exc

    def next_point(self) -> Point2D:
        s = self.next_str().strip()
        parts = s.split(",")
        if len(parts) != 2:
            raise ChfParseError(f"Expected x,y point at line {self.pos}, got {s!r}")
        try:
            return (float(parts[0]), float(parts[1]))
        except ValueError as exc:
            raise ChfParseError(f"Invalid float coordinates at line {self.pos}: {s!r}") from exc

    def expect(self, tag: str) -> None:
        got = self.next_str()
        if got != tag:
            raise ChfParseError(f"Expected {tag!r} at line {self.pos}, got {got!r}")


def _parse_primitive(cur: _LineCursor, gly_type: int, direction: int, version: int) -> PrimitiveGlyph:
    if gly_type == 1:
        return PointGlyph(pt=cur.next_point(), direction=direction)
    if gly_type == 2:
        p0 = cur.next_point()
        p1 = cur.next_point()
        sub_segments: List[Tuple[Point2D, Point2D]] = []
        if version >= 7:
            sub_cnt = cur.next_int()
            for _ in range(sub_cnt):
                sub_segments.append((cur.next_point(), cur.next_point()))
        return SegmentGlyph(p0=p0, p1=p1, sub_segments=sub_segments, direction=direction)
    if gly_type == 3:
        center = cur.next_point()
        radius = cur.next_float()
        start_a = cur.next_float()
        end_a = cur.next_float()
        return ArcGlyph(center=center, radius=radius, start_angle=start_a, end_angle=end_a, direction=direction)
    if gly_type == 4:
        center = cur.next_point()
        radius = cur.next_float()
        return CircleGlyph(center=center, radius=radius, direction=direction)
    if gly_type == 5:
        center = cur.next_point()
        major_ep = cur.next_point()
        minor_ratio = cur.next_float()
        start_a = cur.next_float()
        end_a = cur.next_float()
        return EllipseArcGlyph(
            center=center,
            major_endpoint=major_ep,
            minor_ratio=minor_ratio,
            start_angle=start_a,
            end_angle=end_a,
            direction=direction,
        )
    if gly_type == 6:
        closed = cur.next_int() != 0
        nv = cur.next_int()
        verts: List[PolyVertex] = []
        for _ in range(nv):
            pt = cur.next_point()
            bulge = cur.next_float()
            verts.append(PolyVertex(pt=pt, bulge=bulge))
        return LwPolylineGlyph(closed=closed, vertices=verts, direction=direction)
    if gly_type == 7:
        res_a = cur.next_int()
        res_b = cur.next_int()
        nc = cur.next_int()
        ctrl = [cur.next_point() for _ in range(nc)]
        nk = cur.next_int()
        knots = [cur.next_float() for _ in range(nk)]
        return SplineGlyph(
            control_points=ctrl,
            knots=knots,
            reserved_a=res_a,
            reserved_b=res_b,
            direction=direction,
        )
    raise ChfParseError(f"Unknown primitive gly_type={gly_type} at line {cur.pos}")


def _parse_crafts(cur: _LineCursor) -> CraftsData:
    cur.expect("<Crafts>")
    kerf_side = cur.next_int()
    kerf_width = cur.next_float()

    cur.expect("<PWM Control>")
    pwm_mode = cur.next_int()
    pair_cnt = cur.next_int()
    pairs = [(cur.next_float(), cur.next_float()) for _ in range(pair_cnt)]
    toggle_cnt = cur.next_int()
    toggles = [cur.next_float() for _ in range(toggle_cnt)]
    cur.expect("<End PWM Control>")

    overcut_len = cur.next_float()
    ring_len = cur.next_float()

    cur.expect("<GuideCurve Para>")
    guide = GuideCurvePara(
        leadin_type=cur.next_int(),
        leadin_angle=cur.next_float(),
        leadin_len=cur.next_float(),
        leadin_radius=cur.next_float(),
        lead_enabled=cur.next_int(),
        leadout_type=cur.next_int(),
        leadout_angle=cur.next_float(),
        leadout_len=cur.next_float(),
        leadout_radius=cur.next_float(),
    )
    cur.expect("<End GuideCurve Para>")

    cur.expect("<coolPos Para>")
    cool_cnt = cur.next_int()
    cool_positions = [cur.next_float() for _ in range(cool_cnt)]
    cur.expect("<End coolPos Para>")
    cur.expect("<End Crafts>")

    return CraftsData(
        kerf_side=kerf_side,
        kerf_width=kerf_width,
        pwm=PwmControl(mode=pwm_mode, pairs=pairs, toggles=toggles),
        overcut_len=overcut_len,
        ring_len=ring_len,
        guide_curve=guide,
        cool_positions=cool_positions,
    )


def _parse_contour_body(cur: _LineCursor, version: int) -> ContourGraph:
    tolerance = cur.next_float()
    cur.expect("<Glyphs>")
    total_length = cur.next_float()
    bbox_min = cur.next_point()
    bbox_max = cur.next_point()
    start_pt = cur.next_point()
    end_pt = cur.next_point()
    gly_count = cur.next_int()

    glyphs: List[PrimitiveGlyph] = []
    for _ in range(gly_count):
        hdr = cur.next_str()
        if not hdr.startswith("####Gly:"):
            raise ChfParseError(f"Expected '####Gly:' at line {cur.pos}, got {hdr!r}")
        direction = cur.next_int()
        gly_type = cur.next_int()
        glyphs.append(_parse_primitive(cur, gly_type, direction, version))

    scan_flag = 0
    micro_joints: List[MicroJoint] = []
    vision_enabled = 0
    if version >= 7 and cur.peek() not in ("<Vision Feature>", "<End Glyphs>"):
        scan_flag = cur.next_int()
        micro_cnt = cur.next_int()
        for _ in range(micro_cnt):
            micro_joints.append(
                MicroJoint(pos=cur.next_float(), flag_a=cur.next_int(), flag_b=cur.next_int())
            )
    if version >= 8 and cur.peek() == "<Vision Feature>":
        cur.expect("<Vision Feature>")
        vision_enabled = cur.next_int()
        cur.expect("<End Vision Feature>")

    cur.expect("<End Glyphs>")
    layer = cur.next_int()
    contour_flag = cur.next_int()
    crafts = _parse_crafts(cur)

    return ContourGraph(
        tolerance=tolerance,
        total_length=total_length,
        bbox_min=bbox_min,
        bbox_max=bbox_max,
        start_pt=start_pt,
        end_pt=end_pt,
        glyphs=glyphs,
        scan_flag=scan_flag,
        micro_joints=micro_joints,
        vision_enabled=vision_enabled,
        layer=layer,
        contour_flag=contour_flag,
        crafts=crafts,
    )


def _parse_group_body(cur: _LineCursor, version: int) -> GroupGraph:
    total_length = cur.next_float()
    bbox_min = cur.next_point()
    bbox_max = cur.next_point()
    start_pt = cur.next_point()
    end_pt = cur.next_point()
    elem_count = cur.next_int()

    elements: List[ContourGraph] = []
    for _ in range(elem_count):
        hdr = cur.next_str()
        if not hdr.startswith("####Group elem NO:"):
            raise ChfParseError(f"Expected '####Group elem NO:' at line {cur.pos}, got {hdr!r}")
        elements.append(_parse_contour_body(cur, version))

    layer = cur.next_int()
    group_flag = cur.next_int()
    return GroupGraph(
        total_length=total_length,
        bbox_min=bbox_min,
        bbox_max=bbox_max,
        start_pt=start_pt,
        end_pt=end_pt,
        elements=elements,
        layer=layer,
        group_flag=group_flag,
    )


def _parse_graph(cur: _LineCursor, version: int) -> TopLevelGraph:
    hdr = cur.next_str()
    if not hdr.startswith("####graph NO:"):
        raise ChfParseError(f"Expected '####graph NO:' at line {cur.pos}, got {hdr!r}")
    gtype = cur.next_int()

    if gtype == 8:
        return _parse_contour_body(cur, version)
    if gtype == 9:
        return _parse_group_body(cur, version)
    if gtype == 10:
        anchor = cur.next_point()
        width = cur.next_float()
        height = cur.next_float()
        angle = cur.next_float()
        text = cur.next_str()
        cur.expect("<Text para>")
        para = TextPara(
            font_name=cur.next_str(),
            char_spacing=cur.next_float(),
            line_spacing=cur.next_float(),
            scale_ratio=cur.next_float(),
        )
        cur.expect("<End Text para>")
        group = _parse_group_body(cur, version)
        return TextGraph(anchor=anchor, width=width, height=height, angle=angle, text=text, para=para, group=group)
    if gtype == 11:
        group = _parse_group_body(cur, version)
        cur.expect("<Scan path>")
        path_count = cur.next_int()
        paths: List[ContourGraph] = []
        for _ in range(path_count):
            phdr = cur.next_str()
            if not phdr.startswith("####Path:"):
                raise ChfParseError(f"Expected '####Path:' at line {cur.pos}, got {phdr!r}")
            paths.append(_parse_contour_body(cur, version))
        scan_mode = 4
        if cur.peek() != "<End Scan path>":
            scan_mode = cur.next_int()
        cur.expect("<End Scan path>")
        return ScanGraph(group=group, scan_path=ScanPath(paths=paths, scan_mode=scan_mode))
    if gtype == 12:
        group = _parse_group_body(cur, version)
        link_count = cur.next_int()
        links: List[ContourLinkInfo] = []
        for _ in range(link_count):
            lhdr = cur.next_str()
            if not lhdr.startswith("####ContourEx link info:"):
                raise ChfParseError(f"Expected '####ContourEx link info:' at line {cur.pos}, got {lhdr!r}")
            links.append(
                ContourLinkInfo(
                    int_a=cur.next_int(),
                    int_b=cur.next_int(),
                    values=(cur.next_float(), cur.next_float(), cur.next_float(), cur.next_float()),
                    pt_a=cur.next_point(),
                    pt_b=cur.next_point(),
                )
            )
        return ContourExGraph(group=group, links=links)

    raise ChfParseError(f"Unsupported gtype={gtype} at line {cur.pos}")


def parse_chf_text(text: str) -> ChfDocument:
    """Parse a `.chf` string into a structured `ChfDocument`."""
    lines = text.splitlines()
    if not lines:
        raise ChfParseError("Empty CHF file")
    cur = _LineCursor(lines)
    cur.expect("scFlie")
    version = cur.next_int()
    cur.expect("<Begin Graphs>")
    graph_count = cur.next_int()
    graphs = [_parse_graph(cur, version) for _ in range(graph_count)]
    cur.expect("<End Graphs>")

    vision_ids: List[int] = []
    if version >= 8 and cur.has_next() and cur.peek() == "<Begin Vision>":
        cur.expect("<Begin Vision>")
        vc = cur.next_int()
        vision_ids = [cur.next_int() for _ in range(vc)]
        cur.expect("<End Vision>")

    footer_bool = cur.next_int() if cur.has_next() else 0
    footer_double = cur.next_float() if cur.has_next() else 0.0
    footer_pt_a = cur.next_point() if cur.has_next() else (0.0, 0.0)
    footer_pt_b = cur.next_point() if cur.has_next() else (0.0, 0.0)

    trailing: List[str] = []
    while cur.has_next():
        nxt = cur.next_str()
        if nxt == "eof":
            break
        trailing.append(nxt)

    return ChfDocument(
        version=version,
        graphs=graphs,
        vision_ids=vision_ids,
        footer_bool=footer_bool,
        footer_double=footer_double,
        footer_pt_a=footer_pt_a,
        footer_pt_b=footer_pt_b,
        trailing_sections=trailing,
    )


def parse_chf_file(path: str) -> ChfDocument:
    """Read and parse a `.chf` file from disk."""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return parse_chf_text(f.read())
