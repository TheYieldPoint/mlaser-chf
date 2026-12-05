"""Generate a sample scFlie v9 Gweike mLaser .chf tag and SVG preview."""

from __future__ import annotations

import math
import os
import tempfile

from mlaser_chf import (
    ChfDocument,
    build_circle_contour,
    build_linear_fill_scan,
    build_polyline_contour,
    render_svg,
    validate_document,
    write_chf_file,
)


def main() -> None:
    bulge_90 = math.tan(math.pi / 8.0)

    # Rectangle outline to engrave with 0.10 mm bidirectional linear fill on Layer 6
    etch_band = [[(16.0, 44.0), (54.0, 44.0), (54.0, 50.0), (16.0, 50.0)]]

    doc = ChfDocument(
        version=9,
        graphs=[
            build_linear_fill_scan(etch_band, layer=6, line_spacing=0.10, overscan=60.0, version=9),
            build_circle_contour(35.0, 26.0, 5.0, layer=0, contour_flag=2),
            build_polyline_contour(
                [
                    (13.0, 10.0, 0.0),
                    (57.0, 10.0, bulge_90),
                    (60.0, 13.0, 0.0),
                    (60.0, 52.0, bulge_90),
                    (57.0, 55.0, 0.0),
                    (13.0, 55.0, bulge_90),
                    (10.0, 52.0, 0.0),
                    (10.0, 13.0, bulge_90),
                ],
                closed=True,
                layer=0,
                contour_flag=1,
            ),
        ],
    )

    report = validate_document(doc)
    assert report.ok, f"Validation failed: {report.errors}"

    out_dir = tempfile.gettempdir()
    chf_out = os.path.join(out_dir, "sample_tag_v9.chf")
    svg_out = os.path.join(out_dir, "sample_tag_v9.svg")

    write_chf_file(doc, chf_out)
    with open(svg_out, "w", encoding="utf-8") as f:
        f.write(render_svg(doc))

    print(f"Wrote validated scFlie v9 CHF: {chf_out}")
    print(f"Wrote SVG preview:             {svg_out}")


if __name__ == "__main__":
    main()
