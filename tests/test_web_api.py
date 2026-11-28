"""FastAPI backend & 25-line server-injected HTML tickmark highlighter tests."""

from __future__ import annotations

from pathlib import Path

from tickmark.web.backend.routes.render import _inject_html_tickmarks


def test_html_tickmark_highlighter_wraps_body_text_not_styles_or_svg() -> None:
    fg_po = Path("/home/luca/uni/bbh/api_data/field_guide/01-purchase-order.html").read_text("utf-8")
    out = _inject_html_tickmarks(fg_po, ["Zara K. Pemwood", "PO-55597"], "T2")
    assert '<mark class="tm-hl" id="tm-first">' in out
    assert '<span class="tm-badge">T2</span>' in out
    assert "scrollIntoView" in out
    # Ensure <style> and <svg> were NOT corrupted by <mark> tags
    style_part = out.split("</style>")[0]
    assert "<mark" not in style_part
    svg_part = out.split("<svg")[1].split("</svg>")[0]
    assert "<mark" not in svg_part
