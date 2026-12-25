"""Project, snapshot, and project-file commands."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import click
import websockets

from ..console import _is_ws_401
from ..context import resolve_project_id, resolve_snapshot_id
from ..exceptions import GNS3Error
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


@click.group()
def project():
    """Manage GNS3 projects, snapshots, files, and events."""


@project.command(name="list")
@click.option("--open", "only_open", is_flag=True, help="Show only opened projects")
@click.option("--closed", "only_closed", is_flag=True, help="Show only closed projects")
@click.option("--brief", is_flag=True, help="Compact schema (name, project_id, status) with --json")
@json_opt
@conn_opts
def project_list(only_open, only_closed, brief, output_json):
    """List projects (compact plain text by default; use --json for JSON)."""

    async def _do():
        c = await make_client()
        try:
            projects = await c.get_projects()
            if only_open and not only_closed:
                projects = [p for p in projects if p.get("status") == "opened"]
            elif only_closed and not only_open:
                projects = [p for p in projects if p.get("status") == "closed"]

            if is_json_output(output_json):
                if brief:
                    emit_json(
                        [
                            {
                                "name": p.get("name"),
                                "project_id": p.get("project_id"),
                                "status": p.get("status"),
                            }
                            for p in projects
                        ]
                    )
                else:
                    emit_json(projects)
                return

            if not projects:
                click.echo("(no matching projects)")
                return
            rows = [(p.get("name", ""), p.get("status", "")) for p in projects]
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="get")
@click.argument("project_ident", required=False)
@json_opt
@conn_opts
def project_get(project_ident, output_json):
    """Show details for a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            proj = await c.get_project(pid)
            if is_json_output(output_json):
                emit_json(proj)
            else:
                click.echo(
                    format_kv(
                        [
                            ("Name", proj.get("name")),
                            ("ID", proj.get("project_id")),
                            ("Status", proj.get("status")),
                            ("Path", proj.get("path")),
                            ("Auto open", proj.get("auto_open")),
                            ("Auto start", proj.get("auto_start")),
                            ("Auto close", proj.get("auto_close")),
                        ]
                    )
                )
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="open")
@click.argument("project_ident", required=False)
@json_opt
@conn_opts
def project_open(project_ident, output_json):
    """Open a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            res = await c.open_project(pid)
            if is_json_output(output_json):
                emit_json(res or {"success": True, "project_id": pid})
            else:
                click.echo(f"Opened {res.get('name') or project_ident or pid}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="close")
@click.argument("project_ident", required=False)
@json_opt
@conn_opts
def project_close(project_ident, output_json):
    """Close a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            res = await c.close_project(pid)
            if is_json_output(output_json):
                emit_json(res)
            else:
                click.echo(f"Closed {res.get('name') or project_ident or pid}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="create")
@click.argument("name")
@click.option("--path", help="Optional project path")
@json_opt
@conn_opts
def project_create(name, path, output_json):
    """Create a new project."""

    async def _do():
        c = await make_client()
        try:
            payload: Dict[str, Any] = {"name": name}
            if path:
                payload["path"] = path
            proj = await c.create_project(payload)
            if is_json_output(output_json):
                emit_json(proj)
            else:
                click.echo(f"Created project {proj.get('name', name)}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="update")
@click.argument("project_ident", required=False)
@click.option("--name", help="New project name")
@click.option("--scene-width", type=int)
@click.option("--scene-height", type=int)
@click.option("--zoom", type=int)
@click.option("--snap-to-grid", type=bool)
@click.option("--show-grid", type=bool)
@click.option("--show-interface-labels", type=bool)
@click.option("--auto-close", type=bool)
@click.option("--auto-open", type=bool)
@click.option("--auto-start", type=bool)
@json_opt
@conn_opts
def project_update(
    project_ident,
    name,
    scene_width,
    scene_height,
    zoom,
    snap_to_grid,
    show_grid,
    show_interface_labels,
    auto_close,
    auto_open,
    auto_start,
    output_json,
):
    """Update project settings."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            payload: Dict[str, Any] = {}
            for k, v in [
                ("name", name),
                ("scene_width", scene_width),
                ("scene_height", scene_height),
                ("zoom", zoom),
                ("snap_to_grid", snap_to_grid),
                ("show_grid", show_grid),
                ("show_interface_labels", show_interface_labels),
                ("auto_close", auto_close),
                ("auto_open", auto_open),
                ("auto_start", auto_start),
            ]:
                if v is not None:
                    payload[k] = v
            if not payload:
                raise GNS3Error("No properties specified.")
            res = await c.update_project(pid, payload)
            if is_json_output(output_json):
                emit_json(res)
            else:
                click.echo(f"Updated project {res.get('name', pid)}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="delete")
@click.argument("project_ident")
@json_opt
@conn_opts
def project_delete(project_ident, output_json):
    """Delete a project by name or UUID."""

    async def _do():
        c = await make_client()
        try:
            pid = await resolve_project_id(c, project_ident)
            await c.delete_project(pid)
            if is_json_output(output_json):
                emit_json({"success": True, "project_id": pid})
            else:
                click.echo(f"Deleted project {project_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="duplicate")
@click.argument("project_ident", required=False)
@click.option("--name", required=True, help="New project name")
@click.option("--reset-mac", is_flag=True, help="Reset MAC addresses")
@json_opt
@conn_opts
def project_duplicate(project_ident, name, reset_mac, output_json):
    """Duplicate a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            res = await c.duplicate_project(pid, name, reset_mac)
            if is_json_output(output_json):
                emit_json(res)
            else:
                click.echo(f"Duplicated project to {res.get('name', name)}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="export")
@click.argument("project_ident", required=False)
@click.option("--out", required=True, type=click.Path(), help="Output .gns3project file path")
@json_opt
@conn_opts
def project_export(project_ident, out, output_json):
    """Export a project as a .gns3project archive."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            data = await c.export_project(pid)
            Path(out).write_bytes(data)
            if is_json_output(output_json):
                emit_json({"success": True, "project_id": pid, "bytes": len(data), "path": out})
            else:
                click.echo(f"Exported {len(data)} bytes to {out}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="import")
@click.argument("project_ident", required=False)
@click.option("--file", "in_file", required=True, type=click.Path(exists=True), help=".gns3project archive")
@json_opt
@conn_opts
def project_import(project_ident, in_file, output_json):
    """Import a .gns3project archive into a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            p = Path(in_file)
            res = await c.import_project(pid, p.read_bytes(), p.name)
            if is_json_output(output_json):
                emit_json(res or {"success": True, "project_id": pid})
            else:
                click.echo(f"Imported {in_file}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="load")
@click.argument("path")
@json_opt
@conn_opts
def project_load(path, output_json):
    """Load a project from a server-side .gns3 path."""

    async def _do():
        c = await make_client()
        try:
            res = await c.load_project(path)
            if is_json_output(output_json):
                emit_json(res)
            else:
                click.echo(f"Loaded project {res.get('name', path)}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="lock")
@click.argument("project_ident", required=False)
@json_opt
@conn_opts
def project_lock(project_ident, output_json):
    """Lock all items in a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            await c.lock_project(pid)
            if is_json_output(output_json):
                emit_json({"locked": True, "project_id": pid})
            else:
                click.echo("Locked")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="unlock")
@click.argument("project_ident", required=False)
@json_opt
@conn_opts
def project_unlock(project_ident, output_json):
    """Unlock all items in a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            await c.unlock_project(pid)
            if is_json_output(output_json):
                emit_json({"locked": False, "project_id": pid})
            else:
                click.echo("Unlocked")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="stats")
@click.argument("project_ident", required=False)
@json_opt
@conn_opts
def project_stats(project_ident, output_json):
    """Show node/link/drawing counts for a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            stats = await c.get_project_stats(pid)
            if is_json_output(output_json):
                emit_json(stats)
            else:
                click.echo(format_kv([(k, v) for k, v in stats.items()]))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.command(name="events")
@click.argument("project_ident", required=False)
@click.option("--count", type=int, default=0, help="Stop after N events (0 = stream until Ctrl-C)")
@conn_opts
def project_events(project_ident, count):
    """Stream live WebSocket notifications for a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_ident)
            await c._ensure_auth()
            ws = None
            for attempt in range(2):
                ws_url = f"{c.ws_base_url}/v3/projects/{pid}/notifications/ws?token={c.token}"
                try:
                    ws = await websockets.connect(ws_url)
                    break
                except Exception as exc:
                    if attempt == 0 and _is_ws_401(exc) and c.password is not None:
                        if await c.authenticate():
                            continue
                    raise
            assert ws is not None
            seen = 0
            async with ws:
                async for msg in ws:
                    click.echo(msg)
                    seen += 1
                    if count and seen >= count:
                        break
        finally:
            await c.close()

    run_async(_do())


@project.group(name="snapshot")
def project_snapshot():
    """Manage project snapshots."""


@project_snapshot.command(name="list")
@project_opt
@json_opt
@conn_opts
def snapshot_list(project_id, output_json):
    """List snapshots for a project."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            snaps = await c.get_snapshots(pid)
            if is_json_output(output_json):
                emit_json(snaps)
                return
            if not snaps:
                click.echo("(no snapshots)")
                return
            rows = [(s.get("name", ""), s.get("created_at", "")) for s in snaps]
            click.echo(format_table(rows))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project_snapshot.command(name="create")
@click.argument("name")
@click.option("--description", default="", help="Snapshot description")
@project_opt
@json_opt
@conn_opts
def snapshot_create(name, description, project_id, output_json):
    """Create a project snapshot."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            res = await c.create_snapshot(pid, name, description)
            if is_json_output(output_json):
                emit_json(res)
            else:
                click.echo(f"Created snapshot {res.get('name', name)}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project_snapshot.command(name="restore")
@click.argument("snapshot_ident")
@project_opt
@json_opt
@conn_opts
def snapshot_restore(snapshot_ident, project_id, output_json):
    """Restore a snapshot by name or UUID."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            sid = await resolve_snapshot_id(c, pid, snapshot_ident)
            res = await c.restore_snapshot(pid, sid)
            if is_json_output(output_json):
                emit_json(res or {"success": True, "snapshot_id": sid})
            else:
                click.echo(f"Restored snapshot {snapshot_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project_snapshot.command(name="delete")
@click.argument("snapshot_ident")
@project_opt
@json_opt
@conn_opts
def snapshot_delete(snapshot_ident, project_id, output_json):
    """Delete a snapshot by name or UUID."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            sid = await resolve_snapshot_id(c, pid, snapshot_ident)
            await c.delete_snapshot(pid, sid)
            if is_json_output(output_json):
                emit_json({"success": True, "snapshot_id": sid})
            else:
                click.echo(f"Deleted snapshot {snapshot_ident}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@project.group(name="file")
def project_file():
    """Read or write project-level files."""


@project_file.command(name="read")
@click.argument("file_path")
@project_opt
@conn_opts
def project_file_read(file_path, project_id):
    """Read a project-level file."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            click.echo(await c.get_project_file(pid, file_path))
        finally:
            await c.close()

    run_async(_do())


@project_file.command(name="write")
@click.argument("file_path")
@click.argument("content", required=False)
@click.option("--from-file", type=click.Path(exists=True), help="Read content from local file")
@project_opt
@json_opt
@conn_opts
def project_file_write(file_path, content, from_file, project_id, output_json):
    """Write a project-level file."""
    if from_file:
        body = Path(from_file).read_text(encoding="utf-8")
    elif content is not None:
        body = content
    else:
        raise click.UsageError("Provide content or --from-file.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            await c.write_project_file(pid, file_path, body)
            if is_json_output(output_json):
                emit_json({"success": True, "file_path": file_path})
            else:
                click.echo(f"Wrote {file_path}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)
