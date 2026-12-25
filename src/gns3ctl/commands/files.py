"""Node file and container script commands."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import click

from ..console import send_commands
from ..context import resolve_node_id
from ..formatting import emit_json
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
def file():
    """List, read, and write files inside a node directory."""


@file.command(name="list")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@json_opt
@conn_opts
def file_list(node_arg, project_id, node_id, output_json):
    """List files inside a node directory."""
    node_ident = node_arg or node_id
    if not node_ident:
        raise click.UsageError("Node name or ID is required.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            items = await c.list_node_files(pid, nid)
            if is_json_output(output_json):
                emit_json(items)
                return
            if not items:
                click.echo("(no files)")
                return
            for item in items:
                if isinstance(item, dict):
                    click.echo(item.get("path") or item.get("name") or str(item))
                else:
                    click.echo(str(item))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@file.command(name="read")
@click.argument("node_arg", required=False)
@click.argument("file_path_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--file-path", help="File path inside node directory")
@click.option("--raw", is_flag=True, help="Print raw file text (now the default)")
@json_opt
@conn_opts
def file_read(node_arg, file_path_arg, project_id, node_id, file_path, raw, output_json):
    """Read a file from a node (raw text by default; use --json for JSON wrapper)."""
    node_ident = node_id or node_arg
    target_path = file_path or file_path_arg
    if not node_ident or not target_path:
        raise click.UsageError("Node name and file path are required.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            content = await c.get_node_file(pid, nid, target_path)
            if is_json_output(output_json) and not raw:
                emit_json(
                    {
                        "project_id": pid,
                        "node_id": nid,
                        "file_path": target_path,
                        "content": content,
                    }
                )
            else:
                click.echo(content, nl=False if content.endswith("\n") else True)
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@file.command(name="write")
@click.argument("args", nargs=-1)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--file-path", help="Destination path on node")
@click.option("--from-file", type=click.Path(exists=True), help="Read content from local file")
@click.option("--stdin", "from_stdin", is_flag=True, help="Read content from stdin")
@json_opt
@conn_opts
def file_write(args, project_id, node_id, file_path, from_file, from_stdin, output_json):
    """Write a file inside a node directory.

    Usage:
      gns3ctl file write NODE FILE_PATH CONTENT
      gns3ctl file write NODE FILE_PATH --from-file local.cfg
      gns3ctl file write NODE FILE_PATH --stdin
    """
    node_ident = node_id
    target_path = file_path
    content = None

    remaining = list(args)
    if node_ident is None and remaining:
        node_ident = remaining.pop(0)
    if target_path is None and remaining:
        target_path = remaining.pop(0)

    if from_file:
        content = Path(from_file).read_text(encoding="utf-8")
    elif from_stdin:
        content = sys.stdin.read()
    elif remaining:
        content = " ".join(remaining)

    if not node_ident or not target_path or content is None:
        raise click.UsageError("Node, file path, and content (or --from-file / --stdin) are required.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            await c.write_node_file(pid, nid, target_path, content)
            if is_json_output(output_json):
                emit_json({"success": True, "file_path": target_path})
            else:
                click.echo(f"Wrote {node_ident}:{target_path}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@click.group()
def script():
    """Push and run scripts on container/Linux nodes."""


@script.command(name="push")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--file", "script_file", required=True, type=click.Path(exists=True))
@click.option("--dest", help="Destination path on node")
@json_opt
@conn_opts
def script_push(node_arg, project_id, node_id, script_file, dest, output_json):
    """Upload a local script into a node."""
    node_ident = node_arg or node_id
    if not node_ident:
        raise click.UsageError("Node name or ID is required.")
    content = Path(script_file).read_text(encoding="utf-8")
    destination = dest or f"/tmp/{os.path.basename(script_file)}"

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            await c.write_node_file(pid, nid, destination, content)
            if is_json_output(output_json):
                emit_json({"success": True, "destination": destination, "node_id": nid})
            else:
                click.echo(f"Pushed {script_file} -> {node_ident}:{destination}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@script.command(name="run")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--file", "script_file", required=True, type=click.Path(exists=True))
@click.option("--dest", help="Destination path on node")
@json_opt
@conn_opts
def script_run(node_arg, project_id, node_id, script_file, dest, output_json):
    """Upload, chmod +x, and run a script on a node."""
    node_ident = node_arg or node_id
    if not node_ident:
        raise click.UsageError("Node name or ID is required.")
    content = Path(script_file).read_text(encoding="utf-8")
    destination = dest or f"/tmp/{os.path.basename(script_file)}"

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            await c.write_node_file(pid, nid, destination, content)
            out = await send_commands(
                c, pid, nid, [f"chmod +x {destination}", destination]
            )
            if is_json_output(output_json):
                emit_json(
                    {
                        "success": True,
                        "destination": destination,
                        "console_output": out,
                        "node_id": nid,
                    }
                )
            else:
                click.echo(out)
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@script.command(name="create")
@click.argument("node_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@click.option("--content", required=True)
@click.option("--dest", default="/tmp/gns3ctl_script.sh")
@json_opt
@conn_opts
def script_create(node_arg, project_id, node_id, content, dest, output_json):
    """Create a script file on a node from inline content."""
    node_ident = node_arg or node_id
    if not node_ident:
        raise click.UsageError("Node name or ID is required.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            await c.write_node_file(pid, nid, dest, content)
            if is_json_output(output_json):
                emit_json({"success": True, "destination": dest, "node_id": nid})
            else:
                click.echo(f"Created {node_ident}:{dest}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)
