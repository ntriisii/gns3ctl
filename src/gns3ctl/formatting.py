"""Compact plain-text and JSON output helpers for gns3ctl."""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, Optional, Sequence, Tuple

import click


def emit_json(data: Any, indent: int = 2) -> None:
    click.echo(json.dumps(data, indent=indent, default=str))


def emit_error(
    msg: str,
    *,
    as_json: bool = False,
    extra: Optional[Dict[str, Any]] = None,
    code: int = 1,
) -> None:
    if as_json:
        payload: Dict[str, Any] = {"error": msg}
        if extra:
            payload.update(extra)
        click.echo(json.dumps(payload, indent=2, default=str), err=True)
    else:
        click.echo(f"Error: {msg}", err=True)
    sys.exit(code)


def format_table(rows: Sequence[Sequence[Any]], indent: str = "") -> str:
    """Format rows into lightweight aligned columns with no ASCII borders."""
    if not rows:
        return ""
    str_rows = [["" if cell is None else str(cell) for cell in row] for row in rows]
    ncols = max(len(r) for r in str_rows)
    widths = [0] * ncols
    for r in str_rows:
        for i, cell in enumerate(r):
            if i < ncols - 1 and len(cell) > widths[i]:
                widths[i] = len(cell)

    lines = []
    for r in str_rows:
        padded = []
        for i in range(ncols):
            val = r[i] if i < len(r) else ""
            if i < ncols - 1:
                padded.append(val.ljust(widths[i]))
            else:
                padded.append(val)
        lines.append(indent + "  ".join(padded).rstrip())
    return "\n".join(lines)


def format_kv(pairs: Sequence[Tuple[str, Any]]) -> str:
    """Format key/value pairs skipping None or empty string values."""
    lines = []
    for key, val in pairs:
        if val is None or val == "":
            continue
        lines.append(f"{key}: {val}")
    return "\n".join(lines)


def node_console_label(node: Dict[str, Any]) -> str:
    ctype = node.get("console_type")
    port = node.get("console")
    if ctype and ctype != "none" and port is not None:
        return f"{ctype}:{port}"
    return "-"


def build_port_short_name_map(nodes: Sequence[Dict[str, Any]]) -> Dict[Tuple[str, int, int], str]:
    """Map (node_id, adapter_number, port_number) -> concise port short_name."""
    mapping: Dict[Tuple[str, int, int], str] = {}
    for n in nodes:
        nid = n.get("node_id")
        if not nid:
            continue
        for p in n.get("ports") or []:
            key = (nid, int(p.get("adapter_number", 0)), int(p.get("port_number", 0)))
            label = p.get("short_name") or p.get("name") or f"{key[1]}/{key[2]}"
            mapping[key] = str(label)
    return mapping


def format_link_line(
    link: Dict[str, Any],
    id_to_name: Dict[str, str],
    port_map: Dict[Tuple[str, int, int], str],
    *,
    include_id: bool = False,
) -> str:
    eps = link.get("nodes") or []
    parts = []
    for ep in eps:
        nid = ep.get("node_id", "")
        ad = int(ep.get("adapter_number", 0))
        pn = int(ep.get("port_number", 0))
        node_name = id_to_name.get(nid, nid)
        port_label = port_map.get((nid, ad, pn)) or f"{ad}/{pn}"
        parts.append(f"{node_name}:{port_label}")
    line = " <-> ".join(parts)
    flags = []
    if link.get("suspend"):
        flags.append("suspended")
    if link.get("capturing"):
        flags.append("capturing")
    if flags:
        line += f" [{', '.join(flags)}]"
    if include_id and link.get("link_id"):
        line += f"  {link['link_id']}"
    return line
