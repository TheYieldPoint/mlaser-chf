"""Data model for Gweike mLaser / NexCut `.chf` (`scFlie`) laser job documents."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Union

Point2D = Tuple[float, float]


@dataclass
class PointGlyph:
    """Primitive type 1 (`CEditablePoint`)."""

    pt: Point2D
    direction: int = 1


@dataclass
class SegmentGlyph:
    """Primitive type 2 (`CEditableSegment`)."""

    p0: Point2D
    p1: Point2D
    sub_segments: List[Tuple[Point2D, Point2D]] = field(default_factory=list)
    direction: int = 1


@dataclass
class ArcGlyph:
    """Primitive type 3 (`CEditableArc`)."""

    center: Point2D
    radius: float
    start_angle: float
    end_angle: float
    direction: int = 1


@dataclass
class CircleGlyph:
    """Primitive type 4 (`CEditableCircle`)."""

    center: Point2D
    radius: float
    direction: int = 1


@dataclass
class EllipseArcGlyph:
    """Primitive type 5 (`CEditableEllipsArc`)."""

    center: Point2D
    major_endpoint: Point2D
    minor_ratio: float
    start_angle: float
    end_angle: float
    direction: int = 1


@dataclass
class PolyVertex:
    """Vertex with DXF/AutoCAD bulge factor (`tan(sweep / 4)`)."""

    pt: Point2D
    bulge: float = 0.0


@dataclass
class LwPolylineGlyph:
    """Primitive type 6 (`CEditableLwpoly`)."""

    closed: bool
    vertices: List[PolyVertex]
    direction: int = 1


@dataclass
class SplineGlyph:
    """Primitive type 7 (`CEditableSpline`)."""

    control_points: List[Point2D]
    knots: List[float]
    reserved_a: int = 0
    reserved_b: int = 0
    direction: int = 1


PrimitiveGlyph = Union[
    PointGlyph,
    SegmentGlyph,
    ArcGlyph,
    CircleGlyph,
    EllipseArcGlyph,
    LwPolylineGlyph,
    SplineGlyph,
]


@dataclass
class PwmControl:
    """`<PWM Control>` block inside `<Crafts>`."""

    mode: int = 1
    pairs: List[Tuple[float, float]] = field(default_factory=list)
    toggles: List[float] = field(default_factory=list)


@dataclass
class GuideCurvePara:
    """`<GuideCurve Para>` lead-in/lead-out settings."""

    leadin_type: int = 0
    leadin_angle: float = 90.0
    leadin_len: float = 2.0
    leadin_radius: float = 1.0
    lead_enabled: int = 0
    leadout_type: int = 0
    leadout_angle: float = 90.0
    leadout_len: float = 2.0
    leadout_radius: float = 1.0


@dataclass
class CraftsData:
    """`<Crafts>` machining metadata block."""

    kerf_side: int = -1
    kerf_width: float = 0.0
    pwm: PwmControl = field(default_factory=PwmControl)
    overcut_len: float = 0.0
    ring_len: float = 0.0
    guide_curve: GuideCurvePara = field(default_factory=GuideCurvePara)
    cool_positions: List[float] = field(default_factory=list)


@dataclass
class MicroJoint:
    """Micro-joint / cooling marker entry inside `<Glyphs>` when `version >= 7`."""

    pos: float
    flag_a: int = 0
    flag_b: int = 0


@dataclass
class ContourGraph:
    """Contour body shared by `gtype = 8`, `CGlyGroup` elements, and `<Scan path>` children."""

    tolerance: float = 0.01
    total_length: float = 0.0
    bbox_min: Point2D = (0.0, 0.0)
    bbox_max: Point2D = (0.0, 0.0)
    start_pt: Point2D = (0.0, 0.0)
    end_pt: Point2D = (0.0, 0.0)
    glyphs: List[PrimitiveGlyph] = field(default_factory=list)
    scan_flag: int = 0
    micro_joints: List[MicroJoint] = field(default_factory=list)
    vision_enabled: int = 0
    layer: int = 0
    contour_flag: int = 2
    crafts: CraftsData = field(default_factory=CraftsData)

    @property
    def gtype(self) -> int:
        return 8


@dataclass
class GroupGraph:
    """`CGlyGroup` (`gtype = 9`)."""

    total_length: float = 0.0
    bbox_min: Point2D = (0.0, 0.0)
    bbox_max: Point2D = (0.0, 0.0)
    start_pt: Point2D = (0.0, 0.0)
    end_pt: Point2D = (0.0, 0.0)
    elements: List[ContourGraph] = field(default_factory=list)
    layer: int = 0
    group_flag: int = 1

    @property
    def gtype(self) -> int:
        return 9


@dataclass
class TextPara:
    """`<Text para>` inside `CGlyText` (`gtype = 10`)."""

    font_name: str = ""
    char_spacing: float = 0.0
    line_spacing: float = 0.0
    scale_ratio: float = 1.0


@dataclass
class TextGraph:
    """`CGlyText` (`gtype = 10`)."""

    anchor: Point2D = (0.0, 0.0)
    width: float = 0.0
    height: float = 0.0
    angle: float = 0.0
    text: str = ""
    para: TextPara = field(default_factory=TextPara)
    group: GroupGraph = field(default_factory=GroupGraph)

    @property
    def gtype(self) -> int:
        return 10


@dataclass
class ScanPath:
    """`<Scan path>` block inside `CGlyScan` (`gtype = 11`)."""

    paths: List[ContourGraph] = field(default_factory=list)
    scan_mode: int = 4  # Written before <End Scan path> in scFlie v9


@dataclass
class ScanGraph:
    """`CGlyScan` (`gtype = 11`)."""

    group: GroupGraph
    scan_path: ScanPath

    @property
    def gtype(self) -> int:
        return 11

    @property
    def layer(self) -> int:
        return self.group.layer


@dataclass
class ContourLinkInfo:
    """`####ContourEx link info:` entry in `CGlyContourEx` (`gtype = 12`)."""

    int_a: int = 0
    int_b: int = 0
    values: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    pt_a: Point2D = (0.0, 0.0)
    pt_b: Point2D = (0.0, 0.0)


@dataclass
class ContourExGraph:
    """`CGlyContourEx` (`gtype = 12`)."""

    group: GroupGraph
    links: List[ContourLinkInfo] = field(default_factory=list)

    @property
    def gtype(self) -> int:
        return 12

    @property
    def layer(self) -> int:
        return self.group.layer


TopLevelGraph = Union[ContourGraph, GroupGraph, TextGraph, ScanGraph, ContourExGraph]


@dataclass
class ChfDocument:
    """Complete parsed or constructed `.chf` (`scFlie`) document."""

    version: int = 9
    graphs: List[TopLevelGraph] = field(default_factory=list)
    vision_ids: List[int] = field(default_factory=list)
    footer_bool: int = 0
    footer_double: float = 0.0
    footer_pt_a: Point2D = (0.0, 0.0)
    footer_pt_b: Point2D = (0.0, 0.0)
    trailing_sections: List[str] = field(default_factory=list)
