"""Template, drawing, compute, appliance, image, symbol, and server commands."""

from __future__ import annotations

import re

import click

from ..context import resolve_template_id
from ..drawings import (
    create_ellipse_svg,
    create_line_svg,
    create_rectangle_svg,
    create_text_svg,
)
from ..formatting import emit_json, format_kv, format_table
from .common import (
    conn_opts,
    is_json_output,
    json_opt,
    make_client,
    project_opt,
    resolve_project_for_cmd,
    run_async,
)

_SVG_TEXT_RE = re.compile(r"<text[^>]*>(.*?)</text>", re.DOTALL | re.IGNORECASE)


def _summarize_drawing_svg(svg: str) -> str:
    if not svg:
        return "drawing"
    m = _SVG_TEXT_RE.search(svg)
    if m:
        snippet = m.group(1).replace("\n", " ").strip()
        if len(snippet) > 40:
            snippet = snippet[:37] + "..."
        return f'text "{snippet}"'
    for tag in ("rect", "ellipse", "line", "circle"):
        if f"<{tag}" in svg.lower():
            return tag
    return "svg"


# ---------------------------------------------------------------------------
# Template group
# ---------------------------------------------------------------------------


@click.group()
def template():
    """Manage GNS3 templates."""


@template.command(name="list")
@click.option("--filter", "name_filter", help="Filter templates by substring (case-insensitive)")
@click.option("--type", "template_type", help="Filter by template_type (e.g. dynamips, qemu, iou)")
@click.option("--category", help="Filter by category (e.g. router, switch, guest)")
@click.option("--brief", is_flag=True, help="Compact schema with --json")
@json_opt
@conn_opts
def template_list(name_filter, template_type, category, brief, output_json):
    """List templates (compact text by default)."""
    async def _do():
        c = await make_client()
        try:
            tmpls = await c.get_templates()
            if name_filter:
                lf = name_filter.lower()
                tmpls = [t for t in tmpls if lf in (t.get("name") or "").lower()]
            if template_type:
                lt = template_type.lower()
                tmpls = [t for t in tmpls if (t.get("template_type") or "").lower() == lt]
            if category:
                lc = category.lower()
                tmpls = [t for t in tmpls if (t.get("category") or "").lower() == lc]
            tmpls = sorted(tmpls, key=lambda t: (t.get("name") or "").lower())

            if is_json_output(output_json):
                if brief:
                    emit_json(
                        [
                            {
                                "name": t.get("name"),
                                "template_id": t.get("template_id"),
                                "template_type": t.get("template_type"),
                                "category": t.get("category"),
                            }
                            for t in tmpls
                        ]
                    )
                else:
                    emit_json(tmpls)
                return

            if not tmpls:
                click.echo("(no matching templates)")
                return
            rows = [
                (
                    t.get("name", ""),
                    t.get("template_type", ""),
                    t.get("category", ""),
                )
                for t in tmpls
            ]
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@template.command(name="get")
@click.argument("template_ident")
@json_opt
@conn_opts
def template_get(template_ident, output_json):
    """Show details for a template."""
    async def _do():
        c = await make_client()
        try:
            tid = await resolve_template_id(c, template_ident)
            t = await c.get_template(tid)
            if is_json_output(output_json):
                emit_json(t)
            else:
                click.echo(
                    format_kv(
                        [
                            ("Name", t.get("name")),
                            ("ID", t.get("template_id")),
                            ("Type", t.get("template_type")),
                            ("Category", t.get("category")),
                            ("Compute", t.get("compute_id")),
                            ("Image", t.get("image") or t.get("hda_disk_image") or t.get("path")),
                        ]
                    )
                )
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@template.command(name="duplicate")
@click.argument("template_ident")
@json_opt
@conn_opts
def template_duplicate(template_ident, output_json):
    """Duplicate a template."""
    async def _do():
        c = await make_client()
        try:
            tid = await resolve_template_id(c, template_ident)
            dup = await c.duplicate_template(tid)
            if is_json_output(output_json):
                emit_json(dup)
            else:
                click.echo(f"Duplicated template -> {dup.get('name', dup.get('template_id'))}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@template.command(name="delete")
@click.argument("template_ident")
@json_opt
@conn_opts
def template_delete(template_ident, output_json):
    """Delete a template by name or UUID."""
    async def _do():
        c = await make_client()
        try:
            tid = await resolve_template_id(c, template_ident)
            await c.delete_template(tid)
            if is_json_output(output_json):
                emit_json({"success": True, "template_id": tid})
            else:
                click.echo(f"Deleted template {template_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


# ---------------------------------------------------------------------------
# Drawing group
# ---------------------------------------------------------------------------


@click.group()
def drawing():
    """Manage topology drawings and annotations."""


@drawing.command(name="list")
@project_opt
@json_opt
@conn_opts
def drawing_list(project_id, output_json):
    """List drawings/annotations on the project canvas."""
    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            drawings = await c.get_drawings(pid)
            if is_json_output(output_json):
                emit_json(drawings)
                return
            if not drawings:
                click.echo("(no drawings)")
                return
            rows = [
                (
                    d.get("drawing_id", ""),
                    f"({d.get('x', 0)},{d.get('y', 0)})",
                    _summarize_drawing_svg(d.get("svg", "")),
                )
                for d in drawings
            ]
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@drawing.command(name="get")
@click.argument("drawing_id")
@project_opt
@json_opt
@conn_opts
def drawing_get(drawing_id, project_id, output_json):
    """Show details for a drawing."""
    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            d = await c.get_drawing(pid, drawing_id)
            if is_json_output(output_json):
                emit_json(d)
            else:
                click.echo(
                    format_kv(
                        [
                            ("ID", d.get("drawing_id")),
                            ("Position", f"({d.get('x', 0)}, {d.get('y', 0)}, z={d.get('z', 0)})"),
                            ("Summary", _summarize_drawing_svg(d.get("svg", ""))),
                        ]
                    )
                )
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@drawing.command(name="create")
@project_opt
@click.option("--type", "drawing_type", type=click.Choice(["rectangle", "ellipse", "line", "text"]), required=True)
@click.option("--x", type=int, required=True)
@click.option("--y", type=int, required=True)
@click.option("--z", type=int, default=0)
@click.option("--width", type=int)
@click.option("--height", type=int)
@click.option("--rx", type=int)
@click.option("--ry", type=int)
@click.option("--x2", type=int)
@click.option("--y2", type=int)
@click.option("--text")
@click.option("--fill-color", default="#ffffff")
@click.option("--border-color", default="#000000")
@click.option("--border-width", type=int, default=2)
@click.option("--color", default="#000000")
@click.option("--font-size", type=int, default=10)
@click.option("--font-weight", default="normal")
@click.option("--font-family", default="TypeWriter")
@json_opt
@conn_opts
def drawing_create(
    project_id,
    drawing_type,
    x,
    y,
    z,
    width,
    height,
    rx,
    ry,
    x2,
    y2,
    text,
    fill_color,
    border_color,
    border_width,
    color,
    font_size,
    font_weight,
    font_family,
    output_json,
):
    """Create a rectangle, ellipse, line, or text annotation."""
    dtype = drawing_type.lower()
    if dtype == "rectangle":
        if width is None or height is None:
            raise click.UsageError("--width and --height are required for rectangle.")
        svg = create_rectangle_svg(width, height, fill_color, border_color, border_width)
    elif dtype == "ellipse":
        if rx is None or ry is None:
            raise click.UsageError("--rx and --ry are required for ellipse.")
        svg = create_ellipse_svg(rx, ry, fill_color, border_color, border_width)
    elif dtype == "line":
        if x2 is None or y2 is None:
            raise click.UsageError("--x2 and --y2 are required for line.")
        svg = create_line_svg(x2, y2, color, border_width)
    else:
        if not text:
            raise click.UsageError("--text is required for text drawing.")
        svg = create_text_svg(text, font_size, font_weight, font_family, color)

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            data = {"x": x, "y": y, "z": z or 0, "svg": svg, "rotation": 0}
            created = await c.create_drawing(pid, data)
            if is_json_output(output_json):
                emit_json(created)
            else:
                click.echo(f"Created {dtype} drawing {created.get('drawing_id', '')}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@drawing.command(name="delete")
@project_opt
@click.option("--drawing-id", required=True)
@json_opt
@conn_opts
def drawing_delete(project_id, drawing_id, output_json):
    """Delete a drawing by ID."""
    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            await c.delete_drawing(pid, drawing_id)
            if is_json_output(output_json):
                emit_json({"success": True, "drawing_id": drawing_id})
            else:
                click.echo(f"Deleted drawing {drawing_id}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


# ---------------------------------------------------------------------------
# Compute, Appliance, Image, Symbol, Server
# ---------------------------------------------------------------------------


@click.group()
def compute():
    """Inspect GNS3 compute servers and available images/VMs."""


@compute.command(name="list")
@json_opt
@conn_opts
def compute_list(output_json):
    async def _do():
        c = await make_client()
        try:
            computes = await c.get_computes()
            if is_json_output(output_json):
                emit_json(computes)
                return
            rows = [
                (
                    item.get("compute_id", ""),
                    item.get("name", ""),
                    "connected" if item.get("connected") else "disconnected",
                    f"{item.get('protocol', 'http')}://{item.get('host', '')}:{item.get('port', '')}",
                )
                for item in computes
            ]
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@compute.command(name="docker-images")
@click.argument("compute_id", default="local")
@json_opt
@conn_opts
def compute_docker(compute_id, output_json):
    async def _do():
        c = await make_client()
        try:
            images = await c.get_docker_images(compute_id)
            if is_json_output(output_json):
                emit_json(images)
                return
            if not images:
                click.echo("(no docker images)")
                return
            for img in images:
                click.echo(img.get("image") or str(img))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@click.group()
def appliance():
    """Browse GNS3 appliances."""


@appliance.command(name="list")
@click.option("--filter", "name_filter", help="Filter appliances by substring")
@json_opt
@conn_opts
def appliance_list(name_filter, output_json):
    async def _do():
        c = await make_client()
        try:
            items = await c.get_appliances()
            if name_filter:
                lf = name_filter.lower()
                items = [a for a in items if lf in (a.get("name") or "").lower()]
            if is_json_output(output_json):
                emit_json(items)
                return
            if not items:
                click.echo("(no matching appliances)")
                return
            rows = [(a.get("name", ""), a.get("category", "")) for a in items]
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@click.group()
def image():
    """Manage server images."""


@image.command(name="list")
@click.option("--filter", "name_filter", help="Filter images by substring")
@json_opt
@conn_opts
def image_list(name_filter, output_json):
    async def _do():
        c = await make_client()
        try:
            items = await c.get_images()
            if name_filter:
                lf = name_filter.lower()
                items = [
                    i
                    for i in items
                    if lf in (i.get("filename") or i.get("path") or "").lower()
                ]
            if is_json_output(output_json):
                emit_json(items)
                return
            if not items:
                click.echo("(no matching images)")
                return
            rows = [
                (i.get("filename") or i.get("path") or "", i.get("image_type") or "")
                for i in items
            ]
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@click.group()
def symbol():
    """Browse GNS3 symbols."""


@symbol.command(name="list")
@click.option("--filter", "name_filter", help="Filter symbols by substring")
@json_opt
@conn_opts
def symbol_list(name_filter, output_json):
    async def _do():
        c = await make_client()
        try:
            items = await c.get_symbols()
            if name_filter:
                lf = name_filter.lower()
                items = [s for s in items if lf in (s.get("symbol_id") or "").lower()]
            if is_json_output(output_json):
                emit_json(items)
                return
            if not items:
                click.echo("(no matching symbols)")
                return
            for s in items:
                click.echo(s.get("symbol_id") or str(s))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@symbol.command(name="defaults")
@json_opt
@conn_opts
def symbol_defaults(output_json):
    async def _do():
        c = await make_client()
        try:
            defs = await c.get_default_symbols()
            if is_json_output(output_json):
                emit_json(defs)
            else:
                click.echo(format_kv(list(defs.items())))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@click.group()
def server():
    """Inspect or reload the GNS3 controller."""


@server.command(name="version")
@json_opt
@conn_opts
def server_version(output_json):
    """Show GNS3 server version."""
    async def _do():
        c = await make_client(require_auth=False)
        try:
            ver = await c.get_version()
            if is_json_output(output_json):
                emit_json(ver)
            else:
                click.echo(
                    f"GNS3 {ver.get('version', 'unknown')} ({ver.get('controller_host', '')})"
                )
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@server.command(name="stats")
@json_opt
@conn_opts
def server_stats(output_json):
    """Show GNS3 controller CPU/RAM/project stats."""
    async def _do():
        c = await make_client()
        try:
            stats = await c.get_statistics()
            if is_json_output(output_json):
                emit_json(stats)
            else:
                click.echo(format_kv(list(stats.items())))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@server.command(name="reload")
@json_opt
@conn_opts
def server_reload(output_json):
    """Reload the GNS3 controller configuration."""
    async def _do():
        c = await make_client()
        try:
            res = await c.reload_server()
            if is_json_output(output_json):
                emit_json(res or {"success": True})
            else:
                click.echo("Reloaded server")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)
