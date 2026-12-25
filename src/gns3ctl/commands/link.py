"""Link, filter, and packet capture commands."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict

import click

from ..context import resolve_interface, resolve_link_id, resolve_node_id
from ..formatting import build_port_short_name_map, emit_json, format_kv, format_link_line
from .common import (
    conn_opts,
    is_json_output,
    json_opt,
    make_client,
    project_opt,
    resolve_project_for_cmd,
    run_async,
)


def _split_endpoint(spec: str) -> tuple[str, str]:
    if ":" not in spec:
        raise click.UsageError(
            f"Endpoint '{spec}' must be '<node>:<interface>' (e.g. 'R1:f0/0')."
        )
    node_part, int_part = spec.split(":", 1)
    node_part = node_part.strip()
    int_part = int_part.strip()
    if not node_part or not int_part:
        raise click.UsageError(
            f"Endpoint '{spec}' must be '<node>:<interface>' (e.g. 'R1:f0/0')."
        )
    return node_part, int_part


@click.group()
def link():
    """Manage links, filters, and packet captures."""


@link.command(name="list")
@project_opt
@click.option("--brief", is_flag=True, help="Compact schema with --json")
@json_opt
@conn_opts
def link_list(project_id, brief, output_json):
    """List links with human-readable node and port short names."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            links, nodes = await asyncio.gather(c.get_links(pid), c.get_nodes(pid))
            id_to_name = {n["node_id"]: n["name"] for n in nodes}
            port_map = build_port_short_name_map(nodes)

            if is_json_output(output_json):
                if brief:
                    out = []
                    for lk in links:
                        eps = lk.get("nodes", [])
                        ep_strs = []
                        for e in eps:
                            fallback = f"{e['adapter_number']}/{e['port_number']}"
                            port_label = port_map.get(
                                (e["node_id"], e["adapter_number"], e["port_number"]),
                                fallback,
                            )
                            ep_strs.append(f"{id_to_name.get(e['node_id'], e['node_id'])}:{port_label}")
                        out.append(
                            {
                                "link": " <-> ".join(ep_strs),
                                "link_id": lk.get("link_id"),
                                "suspend": lk.get("suspend", False),
                                "capturing": lk.get("capturing", False),
                            }
                        )
                    emit_json(out)
                else:
                    emit_json(links)
                return

            if not links:
                click.echo("(no links)")
                return
            for lk in links:
                click.echo(format_link_line(lk, id_to_name, port_map))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.command(name="get")
@click.argument("link_ident")
@project_opt
@json_opt
@conn_opts
def link_get(link_ident, project_id, output_json):
    """Show details for a link (UUID or NODE:INTF)."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            lk = await c.get_link(pid, lid)
            if is_json_output(output_json):
                emit_json(lk)
                return
            click.echo(
                format_kv(
                    [
                        ("Link", link_ident),
                        ("ID", lk.get("link_id")),
                        ("Type", lk.get("link_type")),
                        ("Suspended", lk.get("suspend", False)),
                        ("Capturing", lk.get("capturing", False)),
                        ("Capture file", lk.get("capture_file_name")),
                        ("Filters", lk.get("filters") or None),
                    ]
                )
            )
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.command(name="connect")
@click.argument("end_a", required=False)
@click.argument("end_b", required=False)
@project_opt
@click.option("--node-a", "--node-a-id", "node_a", help="Node A name or UUID")
@click.option("--node-b", "--node-b-id", "node_b", help="Node B name or UUID")
@click.option("--int-a", help="Interface on Node A (e.g. f0/0, e0, Gi0/1)")
@click.option("--int-b", help="Interface on Node B (e.g. f0/0, e0, Gi0/1)")
@json_opt
@conn_opts
def link_connect(end_a, end_b, project_id, node_a, node_b, int_a, int_b, output_json):
    """Connect two nodes: 'link connect R1:f0/0 SW1:e0' or --node-a/--int-a/--node-b/--int-b."""
    if end_a and end_b:
        node_a, int_a = _split_endpoint(end_a)
        node_b, int_b = _split_endpoint(end_b)
    elif end_a or end_b:
        raise click.UsageError("Provide both endpoints: link connect <NODE_A:INT_A> <NODE_B:INT_B>")

    if not (node_a and int_a and node_b and int_b):
        raise click.UsageError(
            "Provide '<NODE_A:INT_A> <NODE_B:INT_B>' or --node-a/--int-a/--node-b/--int-b."
        )

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid_a = await resolve_node_id(c, pid, node_a)
            nid_b = await resolve_node_id(c, pid, node_b)
            na, nb = await asyncio.gather(c.get_node(pid, nid_a), c.get_node(pid, nid_b))
            ad_a, p_a = resolve_interface(na, int_a)
            ad_b, p_b = resolve_interface(nb, int_b)
            spec = {
                "nodes": [
                    {"node_id": nid_a, "adapter_number": ad_a, "port_number": p_a},
                    {"node_id": nid_b, "adapter_number": ad_b, "port_number": p_b},
                ]
            }
            created = await c.create_link(pid, spec)
            if is_json_output(output_json):
                emit_json(created)
            else:
                click.echo(f"Connected {na.get('name', node_a)}:{int_a} <-> {nb.get('name', node_b)}:{int_b}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.command(name="disconnect")
@click.argument("link_ident", required=False)
@project_opt
@click.option("--link-id", help="Link UUID or <node>:<interface>")
@click.option("--node-a", help="Alternatively disconnect by Node A + --int-a")
@click.option("--int-a", help="Interface on Node A")
@json_opt
@conn_opts
def link_disconnect(link_ident, project_id, link_id, node_a, int_a, output_json):
    """Disconnect a link: 'link disconnect R1:f0/0' or --link-id/--node-a/--int-a."""
    ident = link_ident or link_id or (f"{node_a}:{int_a}" if node_a and int_a else None)
    if not ident:
        raise click.UsageError("Provide <NODE:INTF>, --link-id, or (--node-a and --int-a).")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            target_lid = await resolve_link_id(c, pid, ident)
            await c.delete_link(pid, target_lid)
            if is_json_output(output_json):
                emit_json({"success": True, "link_id": target_lid})
            else:
                click.echo(f"Disconnected {ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.command(name="update")
@click.argument("link_ident")
@project_opt
@click.option("--suspend/--resume", default=None, help="Suspend or resume link")
@click.option("--color", help="Link color (e.g. #ff0000)")
@click.option("--width", type=int, help="Link line width")
@click.option("--delay", type=int, help="Packet delay in ms")
@click.option("--jitter", type=int, help="Delay jitter in ms")
@click.option("--loss", type=int, help="Packet loss % (0-100)")
@click.option("--corrupt", type=int, help="Packet corruption % (0-100)")
@click.option("--frequency-drop", type=int, help="Drop every Nth packet")
@json_opt
@conn_opts
def link_update(
    link_ident,
    project_id,
    suspend,
    color,
    width,
    delay,
    jitter,
    loss,
    corrupt,
    frequency_drop,
    output_json,
):
    """Update link style, suspend state, or packet filters (delay, loss, corrupt)."""
    payload: Dict[str, Any] = {}
    if suspend is not None:
        payload["suspend"] = suspend
    style: Dict[str, Any] = {}
    if color:
        style["color"] = color
    if width is not None:
        style["width"] = width
    if style:
        payload["link_style"] = style

    filters: Dict[str, Any] = {}
    if delay is not None:
        filters["delay"] = [delay, jitter or 0]
    if loss is not None:
        filters["packet_loss"] = [loss]
    if corrupt is not None:
        filters["corrupt"] = [corrupt]
    if frequency_drop is not None:
        filters["frequency_drop"] = [frequency_drop]
    if filters:
        payload["filters"] = filters

    if not payload:
        raise click.UsageError("Specify at least one option to update.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            res = await c.update_link(pid, lid, payload)
            if is_json_output(output_json):
                emit_json(res)
            else:
                click.echo(f"Updated link {link_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.command(name="suspend")
@click.argument("link_ident")
@project_opt
@json_opt
@conn_opts
def link_suspend(link_ident, project_id, output_json):
    """Suspend traffic on a link."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            res = await c.update_link(pid, lid, {"suspend": True})
            if is_json_output(output_json):
                emit_json(res)
            else:
                click.echo(f"Suspended link {link_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.command(name="resume")
@click.argument("link_ident")
@project_opt
@json_opt
@conn_opts
def link_resume(link_ident, project_id, output_json):
    """Resume traffic on a suspended link."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            res = await c.update_link(pid, lid, {"suspend": False})
            if is_json_output(output_json):
                emit_json(res)
            else:
                click.echo(f"Resumed link {link_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.command(name="reset")
@click.argument("link_ident")
@project_opt
@json_opt
@conn_opts
def link_reset(link_ident, project_id, output_json):
    """Reset a link and clear active packet filters."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            await c.reset_link(pid, lid)
            if is_json_output(output_json):
                emit_json({"success": True, "link_id": lid})
            else:
                click.echo(f"Reset link {link_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.command(name="filters")
@click.argument("link_ident")
@project_opt
@json_opt
@conn_opts
def link_filters(link_ident, project_id, output_json):
    """List available packet filters for a link."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            filters = await c.get_link_filters(pid, lid)
            if is_json_output(output_json):
                emit_json(filters)
                return
            for f in filters:
                click.echo(f"{f.get('name', '')}: {f.get('description', '')}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link.group(name="capture")
def link_capture():
    """Start, stop, and download packet captures on a link."""


@link_capture.command(name="start")
@click.argument("link_ident")
@project_opt
@click.option("--data-link-type", default="DLT_EN10MB", show_default=True)
@click.option("--file-name", help="Optional capture file name")
@json_opt
@conn_opts
def capture_start(link_ident, project_id, data_link_type, file_name, output_json):
    """Start packet capture on a link."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            res = await c.start_capture(pid, lid, data_link_type, file_name)
            if is_json_output(output_json):
                emit_json(res or {"capturing": True, "link_id": lid})
            else:
                click.echo(f"Capture started on {link_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link_capture.command(name="stop")
@click.argument("link_ident")
@project_opt
@json_opt
@conn_opts
def capture_stop(link_ident, project_id, output_json):
    """Stop packet capture on a link."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            res = await c.stop_capture(pid, lid)
            if is_json_output(output_json):
                emit_json(res or {"capturing": False, "link_id": lid})
            else:
                click.echo(f"Capture stopped on {link_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@link_capture.command(name="download")
@click.argument("link_ident")
@click.option("--out", required=True, type=click.Path(), help="Output .pcap path")
@project_opt
@json_opt
@conn_opts
def capture_download(link_ident, out, project_id, output_json):
    """Download a link's .pcap capture file."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            lid = await resolve_link_id(c, pid, link_ident)
            data = await c.download_capture(pid, lid)
            Path(out).write_bytes(data)
            if is_json_output(output_json):
                emit_json({"success": True, "bytes": len(data), "path": out})
            else:
                click.echo(f"Saved {len(data)} bytes to {out}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)
