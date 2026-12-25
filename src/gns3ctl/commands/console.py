"""Console execution (send, config) and interactive attach/reset commands."""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

import click

from ..console import attach_console, parse_command_list, send_commands
from ..context import resolve_node_id
from ..exceptions import GNS3Error
from ..formatting import emit_json
from .common import (
    conn_opts,
    is_json_output,
    json_opt,
    make_client,
    project_opt,
    resolve_project_for_cmd,
    resolve_target_nodes,
    run_async,
)

_IOS_ERROR_RE = re.compile(
    r"(?:%\s*(?:Invalid|Incomplete|Ambiguous|Bad|Error|Overlap|Cannot|Unknown|Permission|Inconsistent)\b.*)",
    re.IGNORECASE,
)


def _extract_error_lines(output: str) -> List[str]:
    return [line.strip() for line in output.splitlines() if _IOS_ERROR_RE.search(line)]


@click.command(name="send")
@click.argument("node", required=False)
@click.argument("commands", required=False)
@project_opt
@click.option("--file", "cmd_file", type=click.Path(), help="File of commands (or '-' for stdin)")
@click.option("--conf", "config_mode", is_flag=True, help="Wrap commands in 'configure terminal' ... 'end'")
@click.option("--save", is_flag=True, help="Append 'write memory' (with --conf)")
@click.option("--no-pager", is_flag=True, help="Send 'terminal length 0' before running commands")
@click.option("--all", "all_nodes", is_flag=True, help="Run on all started text-console nodes")
@click.option("--parallel/--sequential", default=True, help="Run across multiple nodes in parallel")
@click.option("--timeout", type=float, default=10.0, show_default=True, help="Per-command timeout (seconds)")
@click.option("--transport", type=click.Choice(["auto", "ws", "tcp"]), default="auto", show_default=True)
@json_opt
@conn_opts
def send_cmd(
    node,
    commands,
    project_id,
    cmd_file,
    config_mode,
    save,
    no_pager,
    all_nodes,
    parallel,
    timeout,
    transport,
    output_json,
):
    """Send commands to one or more nodes via WebSocket console (/console/ws).

    Examples:
      gns3ctl send R1 "show ip route"
      gns3ctl send R1,R2,R3 "show ip int brief"
      gns3ctl send R1 --file router.cfg --conf --save
      gns3ctl send --all "show version | include uptime"
    """
    file_content = None
    if cmd_file:
        file_content = sys.stdin.read() if cmd_file == "-" else Path(cmd_file).read_text(encoding="utf-8")
    elif commands == "-":
        file_content = sys.stdin.read()
        commands = None

    cmd_list = parse_command_list(commands, file_content)
    if not cmd_list and not config_mode:
        raise click.UsageError("No commands provided. Pass a command string or --file.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            targets = await resolve_target_nodes(
                c, pid, node, all_nodes, started_text_only=all_nodes
            )
            if not targets:
                raise GNS3Error("No matching started text-console nodes found.")

            async def _run_one(name: str, nid: str) -> Dict[str, Any]:
                try:
                    out = await send_commands(
                        c,
                        pid,
                        nid,
                        cmd_list,
                        config_mode=config_mode,
                        save=save,
                        no_pager=no_pager,
                        per_cmd_timeout=timeout,
                        transport=transport,
                    )
                    return {"name": name, "node_id": nid, "output": out, "ok": True}
                except Exception as exc:
                    return {"name": name, "node_id": nid, "error": str(exc), "ok": False}

            if len(targets) > 1 and parallel:
                results = list(await asyncio.gather(*[_run_one(n, nid) for n, nid in targets]))
            else:
                results = [await _run_one(n, nid) for n, nid in targets]

            any_failed = any(not r["ok"] for r in results)
            if is_json_output(output_json):
                emit_json(results[0] if len(results) == 1 else results)
            else:
                for r in results:
                    if len(results) > 1:
                        click.echo(f"=== {r['name']} ===")
                    if r["ok"]:
                        click.echo(r["output"])
                    else:
                        click.echo(f"Error: {r['error']}", err=True)

            if any_failed:
                sys.exit(1)
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@click.command(name="config")
@click.argument("node", required=False)
@project_opt
@click.option("--cmd", "commands", help="Inline ';' or newline-separated config commands")
@click.option("--file", "cmd_file", type=click.Path(), help="Config file (or '-' for stdin)")
@click.option("--save/--no-save", default=False, help="Run 'write memory' after applying config")
@click.option("--all", "all_nodes", is_flag=True, help="Configure all started text-console nodes")
@click.option("--parallel/--sequential", default=True, help="Run in parallel across nodes")
@click.option("--timeout", type=float, default=10.0, show_default=True, help="Per-command timeout (seconds)")
@click.option("--transport", type=click.Choice(["auto", "ws", "tcp"]), default="auto", show_default=True)
@click.option("-q", "--quiet", is_flag=True, help="Print concise per-node status and IOS error lines only")
@json_opt
@conn_opts
def config_cmd(
    node,
    project_id,
    commands,
    cmd_file,
    save,
    all_nodes,
    parallel,
    timeout,
    transport,
    quiet,
    output_json,
):
    """Push device configuration (auto-wraps in 'configure terminal' ... 'end')."""
    file_content = None
    if cmd_file:
        file_content = sys.stdin.read() if cmd_file == "-" else Path(cmd_file).read_text(encoding="utf-8")
    cmd_list = parse_command_list(commands, file_content)
    if not cmd_list:
        raise click.UsageError("Provide --cmd or --file.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            targets = await resolve_target_nodes(
                c, pid, node, all_nodes, started_text_only=all_nodes
            )
            if not targets:
                raise GNS3Error("No matching started text-console nodes found.")

            async def _run_one(name: str, nid: str) -> Dict[str, Any]:
                try:
                    out = await send_commands(
                        c,
                        pid,
                        nid,
                        cmd_list,
                        config_mode=True,
                        save=save,
                        per_cmd_timeout=timeout,
                        transport=transport,
                    )
                    return {"name": name, "node_id": nid, "output": out, "ok": True}
                except Exception as exc:
                    return {"name": name, "node_id": nid, "error": str(exc), "ok": False}

            if len(targets) > 1 and parallel:
                results = list(await asyncio.gather(*[_run_one(n, nid) for n, nid in targets]))
            else:
                results = [await _run_one(n, nid) for n, nid in targets]

            any_failed = any(not r["ok"] for r in results)
            if is_json_output(output_json):
                emit_json(results[0] if len(results) == 1 else results)
            elif quiet:
                for r in results:
                    if not r["ok"]:
                        click.echo(f"{r['name']}: FAIL ({r['error']})", err=True)
                        continue
                    errs = _extract_error_lines(r["output"])
                    if errs:
                        click.echo(f"{r['name']}: WARN ({len(errs)} error line(s))")
                        for line in errs:
                            click.echo(f"  {line}")
                    else:
                        click.echo(f"{r['name']}: ok" + (" (saved)" if save else ""))
            else:
                for r in results:
                    if len(results) > 1:
                        click.echo(f"=== {r['name']} ===")
                    if r["ok"]:
                        click.echo(r["output"])
                    else:
                        click.echo(f"Error: {r['error']}", err=True)

            if any_failed:
                sys.exit(1)
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@click.group()
def console():
    """Attach interactively or reset node consoles."""


@console.command(name="send", hidden=True)
@click.argument("node_or_commands")
@click.argument("commands_arg", required=False)
@project_opt
@click.option("--node-id", help="Node ID or name")
@json_opt
@conn_opts
def console_send(node_or_commands, commands_arg, project_id, node_id, output_json):
    if commands_arg is not None:
        node_ident = node_or_commands
        commands = commands_arg
    else:
        node_ident = node_id
        commands = node_or_commands
    if not node_ident:
        raise click.UsageError("Node name or ID is required.")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_ident)
            out = await send_commands(c, pid, nid, parse_command_list(commands))
            if is_json_output(output_json):
                emit_json({"project_id": pid, "node_id": nid, "output": out})
            else:
                click.echo(out)
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@console.command(name="attach")
@click.argument("node_arg")
@project_opt
@conn_opts
def console_attach(node_arg, project_id):
    """Attach interactively to a node's WebSocket console (Ctrl-] to detach)."""

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            nid = await resolve_node_id(c, pid, node_arg)
            await attach_console(c, pid, nid)
        finally:
            await c.close()

    run_async(_do())


@console.command(name="reset")
@click.argument("node_arg", required=False)
@click.option("--all", "all_nodes", is_flag=True, help="Reset all node consoles")
@project_opt
@json_opt
@conn_opts
def console_reset(node_arg, all_nodes, project_id, output_json):
    """Reset console connection for a node (or --all)."""
    if not node_arg and not all_nodes:
        raise click.UsageError("Node name/ID is required (or pass --all).")

    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            if all_nodes:
                await c.reset_all_consoles(pid)
                if is_json_output(output_json):
                    emit_json({"success": True, "project_id": pid})
                else:
                    click.echo("Reset all consoles")
                return
            nid = await resolve_node_id(c, pid, node_arg)
            await c.reset_node_console(pid, nid)
            if is_json_output(output_json):
                emit_json({"success": True, "node_id": nid})
            else:
                click.echo(f"Reset console on {node_arg}")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@console.command(name="reset-all", hidden=True)
@project_opt
@json_opt
@conn_opts
def console_reset_all(project_id, output_json):
    async def _do():
        c = await make_client()
        try:
            pid, _ = await resolve_project_for_cmd(c, project_id)
            await c.reset_all_consoles(pid)
            if is_json_output(output_json):
                emit_json({"success": True, "project_id": pid})
            else:
                click.echo("Reset all consoles")
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)
