"""Node lifecycle, inspection, and property commands."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Tuple

import click

from ..console import wait_for_console_ready
from ..context import resolve_node_id, resolve_template_id
from ..formatting import (
    build_port_short_name_map,
    emit_json,
    format_kv,
    format_link_line,
    format_table,
    node_console_label,
)
from .common import (
    _parse_kv,
    conn_opts,
    is_json_output,
    json_opt,
    make_client,
    project_opt,
    resolve_project_for_cmd,
    resolve_target_nodes,
    run_async,
)


@click.group()
def node():
    """Manage nodes, properties, ports, lifecycle, and bulk actions."""


@node.command(name="list")
@project_opt
@click.option("--started", is_flag=True, help="Show only started nodes")
@click.option("--stopped", is_flag=True, help="Show only stopped nodes")
@click.option("--names", is_flag=True, help="Print node names only (one per line)")
@click.option("--wide", is_flag=True, help="Include coordinates and node IDs")
@click.option("--brief", is_flag=True, help="Compact summary schema with --json")
@json_opt
@conn_opts
def node_list(project_id, started, stopped, names, wide, brief, output_json):
    """List nodes (compact plain text by default; use --json for JSON)."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nodes = sorted(await c.get_nodes(pid), key=lambda n: n.get("name", ""))
            if started and not stopped:
                nodes = [n for n in nodes if n.get("status") == "started"]
            elif stopped and not started:
                nodes = [n for n in nodes if n.get("status") != "started"]

            if is_json_output(output_json):
                if brief:
                    emit_json(
                        [
                            {
                                "name": n.get("name"),
                                "node_id": n.get("node_id"),
                                "node_type": n.get("node_type"),
                                "status": n.get("status"),
                                "console_type": n.get("console_type"),
                                "console": n.get("console"),
                                "x": n.get("x"),
                                "y": n.get("y"),
                            }
                            for n in nodes
                        ]
                    )
                elif names:
                    emit_json([n.get("name") for n in nodes])
                else:
                    emit_json(nodes)
                return

            if not nodes:
                click.echo("(no matching nodes)")
                return
            if names:
                for n in nodes:
                    click.echo(n.get("name", ""))
                return
            rows = []
            for n in nodes:
                row = [
                    n.get("name", ""),
                    n.get("node_type", ""),
                    n.get("status", ""),
                    node_console_label(n),
                ]
                if wide:
                    row.append(f"({n.get('x', 0)},{n.get('y', 0)})")
                    row.append(n.get("node_id", ""))
                rows.append(row)
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="get")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@json_opt
@conn_opts
def node_get(node_arg, project_id, node_id, output_json):
    """Show details for a single node."""
    node_ident = node_arg or node_id
    if not node_ident:
        raise click.UsageError("Node name or ID is required.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            n = await c.get_node(pid, nid)
            if is_json_output(output_json):
                emit_json(n)
                return
            props = n.get("properties") or {}
            click.echo(
                format_kv(
                    [
                        ("Name", n.get("name")),
                        ("ID", n.get("node_id")),
                        ("Type", n.get("node_type")),
                        ("Status", n.get("status")),
                        ("Console", node_console_label(n)),
                        ("Position", f"({n.get('x', 0)}, {n.get('y', 0)})"),
                        ("RAM", props.get("ram")),
                        ("CPUs", props.get("cpus")),
                        ("Ports", len(n.get("ports") or [])),
                    ]
                )
            )
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="ports")
@click.argument("node_arg")
@project_opt
@click.option("--free", is_flag=True, help="Show only unconnected ports")
@click.option("--connected", is_flag=True, help="Show only connected ports")
@json_opt
@conn_opts
def node_ports(node_arg, project_id, free, connected, output_json):
    """Show ports/interfaces of a node and their link status."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_arg)
            n, links = await asyncio.gather(c.get_node(pid, nid), c.get_node_links(pid, nid))
            used: Dict[Tuple[int, int], str] = {}
            for lk in links:
                for ep in lk.get("nodes", []):
                    if ep.get("node_id") == nid:
                        used[(ep["adapter_number"], ep["port_number"])] = lk["link_id"]
            out = []
            for p in n.get("ports", []):
                key = (p["adapter_number"], p["port_number"])
                is_conn = key in used
                if free and not connected and is_conn:
                    continue
                if connected and not free and not is_conn:
                    continue
                out.append(
                    {
                        "name": p.get("name"),
                        "short_name": p.get("short_name"),
                        "adapter_number": p.get("adapter_number"),
                        "port_number": p.get("port_number"),
                        "link_type": p.get("link_type"),
                        "connected": is_conn,
                        "link_id": used.get(key),
                    }
                )
            if is_json_output(output_json):
                emit_json(out)
                return
            if not out:
                click.echo("(no matching ports)")
                return
            rows = [
                (
                    p.get("short_name") or p.get("name") or "",
                    p.get("name") or "",
                    f"{p['adapter_number']}/{p['port_number']}",
                    p.get("link_type") or "",
                    "connected" if p["connected"] else "free",
                )
                for p in out
            ]
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="create")
@project_opt
@click.option("-t", "--template", "--template-id", "template_ident", required=True, help="Template name or UUID")
@click.option("-n", "--name", help="Node name")
@click.option("--x", type=int, default=0, help="X coordinate")
@click.option("--y", type=int, default=0, help="Y coordinate")
@click.option("--compute-id", help="Compute ID (default: template default)")
@click.option("--prop", "props", multiple=True, help="Post-create property override (key=value)")
@json_opt
@conn_opts
def node_create(project_id, template_ident, name, x, y, compute_id, props, output_json):
    """Create a node from a template (by name or UUID)."""
    extra_props = _parse_kv(props) if props else {}

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            tid = await resolve_template_id(c, template_ident)
            payload: Dict[str, Any] = {"x": x, "y": y}
            if name:
                payload["name"] = name
            if compute_id:
                payload["compute_id"] = compute_id
            created = await c.create_node_from_template(pid, tid, payload)
            if extra_props:
                created = await c.update_node(
                    pid, created["node_id"], {"properties": extra_props}
                )
            if is_json_output(output_json):
                emit_json(created)
            else:
                click.echo(f"Created {created['name']} ({created.get('node_type', '')})")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="create-raw")
@project_opt
@click.option("--name", required=True, help="Node name")
@click.option("--node-type", required=True, help="GNS3 node_type (e.g. ethernet_switch, vpcs, iou, dynamips, qemu, docker, cloud, nat)")
@click.option("--compute-id", default="local", show_default=True)
@click.option("--x", type=int, default=0)
@click.option("--y", type=int, default=0)
@click.option("--symbol", help="Symbol path")
@click.option("--prop", "props", multiple=True, help="Node property key=value")
@json_opt
@conn_opts
def node_create_raw(project_id, name, node_type, compute_id, x, y, symbol, props, output_json):
    """Create a node directly via POST /nodes."""
    node_props = _parse_kv(props) if props else {}

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            payload: Dict[str, Any] = {
                "name": name,
                "node_type": node_type,
                "compute_id": compute_id,
                "x": x,
                "y": y,
                "properties": node_props,
            }
            if symbol:
                payload["symbol"] = symbol
            created = await c.create_node(pid, payload)
            if is_json_output(output_json):
                emit_json(created)
            else:
                click.echo(f"Created {created['name']} ({created.get('node_type', node_type)})")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="set")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--name", help="New name")
@click.option("--x", type=int, help="X coordinate")
@click.option("--y", type=int, help="Y coordinate")
@click.option("--z", type=int, help="Z coordinate")
@click.option("--locked", type=bool, help="Lock position")
@click.option("--console", type=int, help="Console TCP port")
@click.option("--console-type", help="Console type (telnet, ssh, vnc, spice, none)")
@click.option("--console-auto-start", type=bool, help="Auto-start console")
@click.option("--symbol", help="Node symbol")
@click.option("--port-name-format", help="Port name format")
@click.option("--ram", type=int, help="RAM in MB (sets properties.ram)")
@click.option("--cpus", type=int, help="Number of CPUs (sets properties.cpus)")
@click.option("--adapters", type=int, help="Network adapters (sets properties.adapters)")
@click.option("--nvram", type=int, help="NVRAM in KB (sets properties.nvram)")
@click.option("--idlepc", help="Dynamips idlepc (sets properties.idlepc)")
@click.option("--slot", "slots", multiple=True, help="Slot adapter e.g. --slot 1=PA-2FE-TX")
@click.option("--prop", "props", multiple=True, help="Any node property key=value (inside properties)")
@json_opt
@conn_opts
def node_set(
    node_arg,
    project_id,
    node_id,
    name,
    x,
    y,
    z,
    locked,
    console,
    console_type,
    console_auto_start,
    symbol,
    port_name_format,
    ram,
    cpus,
    adapters,
    nvram,
    idlepc,
    slots,
    props,
    output_json,
):
    """Update node top-level fields and/or nested `properties`."""
    node_ident = node_arg or node_id
    if not node_ident:
        raise click.UsageError("Node name or ID is required.")

    top: Dict[str, Any] = {}
    for k, v in [
        ("name", name),
        ("x", x),
        ("y", y),
        ("z", z),
        ("locked", locked),
        ("console", console),
        ("console_type", console_type),
        ("console_auto_start", console_auto_start),
        ("symbol", symbol),
        ("port_name_format", port_name_format),
    ]:
        if v is not None:
            top[k] = v

    nested: Dict[str, Any] = _parse_kv(props) if props else {}
    for k, v in [
        ("ram", ram),
        ("cpus", cpus),
        ("adapters", adapters),
        ("nvram", nvram),
        ("idlepc", idlepc),
    ]:
        if v is not None:
            nested[k] = v

    for s in slots:
        if "=" not in s:
            raise click.BadParameter(f"Expected --slot N=ADAPTER, got '{s}'")
        slot_num, adapter = s.split("=", 1)
        key = slot_num.strip()
        if not key.startswith("slot"):
            key = f"slot{key}"
        nested[key] = adapter.strip()

    if nested:
        top["properties"] = nested
    if not top:
        raise click.UsageError("No properties to update.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            updated = await c.update_node(pid, nid, top)
            if is_json_output(output_json):
                emit_json(updated)
            else:
                click.echo(f"Updated {updated['name']}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="delete")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@json_opt
@conn_opts
def node_delete(node_arg, project_id, node_id, output_json):
    """Delete one or more nodes (comma-separated)."""
    node_ident = node_arg or node_id
    if not node_ident:
        raise click.UsageError("Node name or ID is required.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            targets = await resolve_target_nodes(c, pid, node_ident, False)
            results = []
            for name, nid in targets:
                await c.delete_node(pid, nid)
                results.append({"success": True, "node": name, "node_id": nid})
            if is_json_output(output_json):
                emit_json(results[0] if len(results) == 1 else results)
            else:
                click.echo("Deleted " + ", ".join(r["node"] for r in results))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="duplicate")
@click.argument("node_arg")
@project_opt
@click.option("--x", type=int, default=50)
@click.option("--y", type=int, default=50)
@click.option("--z", type=int, default=1)
@json_opt
@conn_opts
def node_duplicate(node_arg, project_id, x, y, z, output_json):
    """Duplicate an existing node."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_arg)
            dup = await c.duplicate_node(pid, nid, x=x, y=y, z=z)
            if is_json_output(output_json):
                emit_json(dup)
            else:
                click.echo(f"Duplicated {node_arg} -> {dup['name']}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="start")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--all", "all_nodes", is_flag=True, help="Start all nodes in project")
@click.option("--no-wait", is_flag=True, help="Return immediately without waiting for console prompt")
@click.option("--timeout", type=int, default=180, show_default=True)
@json_opt
@conn_opts
def node_start(node_arg, project_id, node_id, all_nodes, no_wait, timeout, output_json):
    """Start one or more nodes (or --all) and wait for console readiness."""
    node_ident = node_arg or node_id
    if not node_ident and not all_nodes:
        raise click.UsageError("Node name/ID is required (or pass --all).")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            if all_nodes and no_wait:
                await c.start_all_nodes(pid)
                if is_json_output(output_json):
                    emit_json({"success": True, "project_id": pid, "action": "start_all"})
                else:
                    click.echo("Started all nodes")
                return

            targets = await resolve_target_nodes(c, pid, node_ident, all_nodes)

            async def _start_one(name: str, nid: str) -> Dict[str, Any]:
                res = await c.start_node(pid, nid)
                if no_wait:
                    return res or {"node_id": nid, "name": name, "status": "started"}
                ready, info = await wait_for_console_ready(c, pid, nid, timeout=float(timeout))
                node_info = await c.get_node(pid, nid)
                return {
                    "node_id": node_info.get("node_id"),
                    "name": node_info.get("name"),
                    "status": node_info.get("status"),
                    "console": node_info.get("console"),
                    "console_ready": ready,
                    "console_tail": info,
                }

            results = await asyncio.gather(*[_start_one(n, nid) for n, nid in targets])
            if is_json_output(output_json):
                emit_json(results[0] if len(results) == 1 else list(results))
                return
            rows = []
            for r in results:
                extra = ""
                if not no_wait:
                    extra = "ready" if r.get("console_ready") else r.get("console_tail", "not ready")
                rows.append((r.get("name", ""), r.get("status", ""), extra))
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="stop")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--all", "all_nodes", is_flag=True)
@json_opt
@conn_opts
def node_stop(node_arg, project_id, node_id, all_nodes, output_json):
    """Stop one or more nodes (or --all)."""
    node_ident = node_arg or node_id
    if not node_ident and not all_nodes:
        raise click.UsageError("Node name/ID is required (or pass --all).")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            if all_nodes:
                await c.stop_all_nodes(pid)
                if is_json_output(output_json):
                    emit_json({"success": True, "action": "stop_all"})
                else:
                    click.echo("Stopped all nodes")
                return
            targets = await resolve_target_nodes(c, pid, node_ident, False)
            results = await asyncio.gather(*[c.stop_node(pid, nid) for _, nid in targets])
            if is_json_output(output_json):
                emit_json(results[0] if len(results) == 1 else list(results))
            else:
                click.echo("Stopped " + ", ".join(n for n, _ in targets))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="suspend")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--all", "all_nodes", is_flag=True)
@json_opt
@conn_opts
def node_suspend(node_arg, project_id, node_id, all_nodes, output_json):
    """Suspend one or more nodes (or --all)."""
    node_ident = node_arg or node_id
    if not node_ident and not all_nodes:
        raise click.UsageError("Node name/ID is required (or pass --all).")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            if all_nodes:
                await c.suspend_all_nodes(pid)
                if is_json_output(output_json):
                    emit_json({"success": True, "action": "suspend_all"})
                else:
                    click.echo("Suspended all nodes")
                return
            targets = await resolve_target_nodes(c, pid, node_ident, False)
            results = await asyncio.gather(*[c.suspend_node(pid, nid) for _, nid in targets])
            if is_json_output(output_json):
                emit_json(results[0] if len(results) == 1 else list(results))
            else:
                click.echo("Suspended " + ", ".join(n for n, _ in targets))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="reload")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--all", "all_nodes", is_flag=True)
@json_opt
@conn_opts
def node_reload(node_arg, project_id, node_id, all_nodes, output_json):
    """Reload one or more nodes (or --all)."""
    node_ident = node_arg or node_id
    if not node_ident and not all_nodes:
        raise click.UsageError("Node name/ID is required (or pass --all).")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            if all_nodes:
                await c.reload_all_nodes(pid)
                if is_json_output(output_json):
                    emit_json({"success": True, "action": "reload_all"})
                else:
                    click.echo("Reloaded all nodes")
                return
            targets = await resolve_target_nodes(c, pid, node_ident, False)
            results = await asyncio.gather(*[c.reload_node(pid, nid) for _, nid in targets])
            if is_json_output(output_json):
                emit_json(results[0] if len(results) == 1 else list(results))
            else:
                click.echo("Reloaded " + ", ".join(n for n, _ in targets))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="start-all", hidden=True)
@project_opt
@json_opt
@conn_opts
def node_start_all(project_id, output_json):
    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            await c.start_all_nodes(pid)
            if is_json_output(output_json):
                emit_json({"success": True, "project_id": pid, "action": "start_all"})
            else:
                click.echo("Started all nodes")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="stop-all", hidden=True)
@project_opt
@json_opt
@conn_opts
def node_stop_all(project_id, output_json):
    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            await c.stop_all_nodes(pid)
            if is_json_output(output_json):
                emit_json({"success": True, "project_id": pid, "action": "stop_all"})
            else:
                click.echo("Stopped all nodes")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="reload-all", hidden=True)
@project_opt
@json_opt
@conn_opts
def node_reload_all(project_id, output_json):
    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            await c.reload_all_nodes(pid)
            if is_json_output(output_json):
                emit_json({"success": True, "project_id": pid, "action": "reload_all"})
            else:
                click.echo("Reloaded all nodes")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="links")
@click.argument("node_arg")
@project_opt
@json_opt
@conn_opts
def node_links(node_arg, project_id, output_json):
    """List links attached to a node."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_arg)
            links = await c.get_node_links(pid, nid)
            if is_json_output(output_json):
                emit_json(links)
                return
            if not links:
                click.echo("(no links)")
                return
            nodes = await c.get_nodes(pid)
            id_to_name = {n["node_id"]: n["name"] for n in nodes}
            port_map = build_port_short_name_map(nodes)
            for lk in links:
                click.echo(format_link_line(lk, id_to_name, port_map))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="isolate")
@click.argument("node_arg")
@project_opt
@json_opt
@conn_opts
def node_isolate(node_arg, project_id, output_json):
    """Isolate a node by suspending all its links."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_arg)
            await c.isolate_node(pid, nid)
            if is_json_output(output_json):
                emit_json({"isolated": True, "node_id": nid})
            else:
                click.echo(f"Isolated {node_arg}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="unisolate")
@click.argument("node_arg")
@project_opt
@json_opt
@conn_opts
def node_unisolate(node_arg, project_id, output_json):
    """Restore links on an isolated node."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_arg)
            await c.unisolate_node(pid, nid)
            if is_json_output(output_json):
                emit_json({"isolated": False, "node_id": nid})
            else:
                click.echo(f"Unisolated {node_arg}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@node.command(name="idlepc")
@click.argument("node_arg")
@click.option("--proposals", is_flag=True, help="List idlepc proposals instead of auto-computing")
@project_opt
@json_opt
@conn_opts
def node_idlepc(node_arg, proposals, project_id, output_json):
    """Auto-compute or list Dynamips idle-PC values."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_arg)
            res = await (c.idlepc_proposals(pid, nid) if proposals else c.auto_idlepc(pid, nid))
            if is_json_output(output_json):
                emit_json(res)
            elif isinstance(res, list):
                click.echo("\n".join(str(x) for x in res))
            elif isinstance(res, dict):
                click.echo(res.get("idlepc") or format_kv(list(res.items())))
            else:
                click.echo(str(res))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)
