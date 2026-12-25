"""SVG drawing helpers for GNS3 topology annotations."""

from __future__ import annotations

import html


def create_rectangle_svg(
    width: int,
    height: int,
    fill_color: str = "#ffffff",
    border_color: str = "#000000",
    border_width: int = 2,
) -> str:
    return (
        f'<svg height="{height}" width="{width}">'
        f'<rect fill="{html.escape(fill_color, quote=True)}" fill-opacity="1.0" '
        f'height="{height}" stroke="{html.escape(border_color, quote=True)}" '
        f'stroke-width="{border_width}" width="{width}" />'
        f"</svg>"
    )


def create_ellipse_svg(
    rx: int,
    ry: int,
    fill_color: str = "#ffffff",
    border_color: str = "#000000",
    border_width: int = 2,
) -> str:
    w, h = rx * 2, ry * 2
    return (
        f'<svg height="{h}" width="{w}">'
        f'<ellipse cx="{rx}" cy="{ry}" fill="{html.escape(fill_color, quote=True)}" '
        f'fill-opacity="1.0" rx="{rx}" ry="{ry}" '
        f'stroke="{html.escape(border_color, quote=True)}" stroke-width="{border_width}" />'
        f"</svg>"
    )


def create_line_svg(
    x2: int,
    y2: int,
    color: str = "#000000",
    border_width: int = 2,
) -> str:
    w = max(abs(x2), 1)
    h = max(abs(y2), 1)
    return (
        f'<svg height="{h}" width="{w}">'
        f'<line stroke="{html.escape(color, quote=True)}" stroke-width="{border_width}" '
        f'x1="0" x2="{x2}" y1="0" y2="{y2}" />'
        f"</svg>"
    )


def create_text_svg(
    text: str,
    font_size: int = 10,
    font_weight: str = "normal",
    font_family: str = "TypeWriter",
    color: str = "#000000",
) -> str:
    lines = text.splitlines() or [text]
    max_len = max((len(line) for line in lines), default=1)
    width = max(int(max_len * font_size * 0.65) + 12, 40)
    line_height = int(font_size * 1.4) + 2
    height = max(len(lines) * line_height + 6, 20)
    escaped = html.escape(text, quote=True)
    return (
        f'<svg height="{height}" width="{width}">'
        f'<text fill="{html.escape(color, quote=True)}" fill-opacity="1.0" '
        f'font-family="{html.escape(font_family, quote=True)}" '
        f'font-size="{font_size}" font-weight="{html.escape(font_weight, quote=True)}">'
        f"{escaped}</text>"
        f"</svg>"
    )
