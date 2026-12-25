"""gns3ctl - Stateless, token-efficient GNS3 v3 CLI."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List

import click

from . import __version__
from .auth import save_auth
from .client import GNS3Client
from .commands.common import (
    _parse_kv,
    conn_opts,
    current_settings,
    is_json_output,
    json_opt,
    make_client,
    project_opt,
    resolve_project_for_cmd,
    run_async,
)
from .commands.console import config_cmd, console, send_cmd
from .commands.files import file, script
from .commands.link import link
from .commands.node import node
from .commands.project import project
from .commands.resources import appliance, compute, drawing, image, server, symbol, template
from .config import load_user_config, save_user_config
from .exceptions import GNS3Error
from .formatting import (
    build_port_short_name_map,
    emit_json,
    format_link_line,
    format_table,
    node_console_label,
)

__all__ = ["_parse_kv", "cli", "main"]


def _store_root_json(ctx: click.Context, _param: click.Parameter, value: bool) -> None:
    if value:
        ctx.meta["json"] = True


def _store_root_project(ctx: click.Context, _param: click.Parameter, value: str | None) -> None:
    if value is not None:
        ctx.meta["project"] = value


@click.group()
@click.version_option(version=__version__, prog_name="gns3ctl")
@click.option(
    "-p",
    "--project",
    "--project-id",
    "root_project",
    default=None,
    expose_value=False,
    callback=_store_root_project,
    help="Project name or UUID (defaults to GNS3_PROJECT or sole open project)",
)
@click.option(
    "--json",
    "root_json",
    is_flag=True,
    default=False,
    expose_value=False,
    callback=_store_root_json,
    help="Output machine-readable JSON",
)
@conn_opts
def cli():
    """gns3ctl - Stateless GNS3 v3 CLI with WebSocket console and compact output."""


# ---------------------------------------------------------------------------
# Top-level commands: status, doctor, login
# ---------------------------------------------------------------------------


@cli.command(name="status")
@project_opt
@click.option("-l", "--links", "show_links", is_flag=True, help="Include topology links")
@json_opt
@conn_opts
def status_cmd(project_id, show_links, output_json):
    """One-shot compact overview of active project and nodes (and optional links)."""

    async def _do():
        c = await make_client()
        try:
            pid, src = await resolve_project_for_cmd(c, project_id)
            coros = [c.get_project(pid), c.get_nodes(pid)]
            if show_links:
                coros.append(c.get_links(pid))
            results = await asyncio.gather(*coros)
            proj, nodes = results[0], sorted(results[1], key=lambda n: n.get("name", ""))
            links = results[2] if show_links else None

            if is_json_output(output_json):
                payload: Dict[str, Any] = {
                    "project": {
                        "name": proj.get("name"),
                        "project_id": proj.get("project_id"),
                        "status": proj.get("status"),
                        "source": src,
                    },
                    "nodes": [
                        {
                            "name": n.get("name"),
                            "node_type": n.get("node_type"),
                            "status": n.get("status"),
                            "console_type": n.get("console_type"),
                            "console": n.get("console"),
                        }
                        for n in nodes
                    ],
                }
                if links is not None:
                    id_to_name = {n["node_id"]: n["name"] for n in nodes}
                    port_map = build_port_short_name_map(nodes)
                    payload["links"] = [
                        format_link_line(lk, id_to_name, port_map) for lk in links
                    ]
                emit_json(payload)
                return

            started = sum(1 for n in nodes if n.get("status") == "started")
            click.echo(
                f"Project: {proj.get('name')} ({proj.get('status')}, {started}/{len(nodes)} started)"
            )
            if nodes:
                rows = [
                    (
                        n.get("name", ""),
                        n.get("node_type", ""),
                        n.get("status", ""),
                        node_console_label(n),
                    )
                    for n in nodes
                ]
                click.echo(format_table(rows, indent="  "))
            else:
                click.echo("  (no nodes)")

            if links is not None:
                click.echo(f"Links: {len(links)}")
                if links:
                    id_to_name = {n["node_id"]: n["name"] for n in nodes}
                    port_map = build_port_short_name_map(nodes)
                    for lk in links:
                        click.echo("  " + format_link_line(lk, id_to_name, port_map))
        finally:
            await c.close()

    run_async(_do(), output_json=output_json)


@cli.command(name="doctor")
@json_opt
@conn_opts
def doctor_cmd(output_json):
    """Check server connectivity, version, and open projects."""

    async def _do():
        settings = current_settings()
        report: Dict[str, Any] = {
            "server_url": settings.base_url,
            "server_ok": False,
            "version": None,
            "open_projects": [],
            "issues": [],
        }

        c = await make_client(require_auth=False)
        try:
            try:
                ver = await c.get_version()
                report["server_ok"] = True
                report["version"] = ver.get("version")
            except GNS3Error as exc:
                report["issues"].append(f"Server unreachable: {exc}")

            if report["server_ok"]:
                try:
                    projects = await c.get_projects()
                    report["open_projects"] = sorted(
                        p.get("name", "") for p in projects if p.get("status") == "opened"
                    )
                except GNS3Error as exc:
                    report["issues"].append(f"Authentication failed: {exc}")
        finally:
            await c.close()

        if is_json_output(output_json):
            emit_json(report)
            return

        click.echo(
            f"Server: {report['server_url']} "
            + (f"(OK, GNS3 {report['version']})" if report["server_ok"] else "(UNREACHABLE)")
        )
        opened_list: List[str] = report["open_projects"]
        click.echo(
            "Open projects: " + (", ".join(opened_list) if opened_list else "(none)")
        )
        for issue in report["issues"]:
            click.echo(f"Issue: {issue}")

    run_async(_do(), output_json=output_json)


@cli.command(name="login")
@json_opt
@conn_opts
def login_cmd(output_json):
    """Save remote server URL/username and cache a token (optional for local use)."""

    async def _do():
        settings = current_settings()
        password = settings.password
        if password is None:
            password = click.prompt(
                f"Password for {settings.username}@{settings.base_url}", hide_input=True
            )

        client = GNS3Client(
            host=settings.host,
            port=settings.port,
            username=settings.username,
            password=password,
            use_https=settings.use_https,
            verify_ssl=settings.verify_ssl,
            timeout=settings.timeout,
        )
        try:
            token = await client.authenticate_or_raise()
            auth_path = save_auth(client.base_url, token, settings.username, password=None)
            cfg = load_user_config()
            cfg["url"] = client.base_url
            cfg["username"] = settings.username
            if not settings.verify_ssl:
                cfg["verify_ssl"] = False
            cfg_path = save_user_config(cfg)
            if is_json_output(output_json):
                emit_json(
                    {
                        "success": True,
                        "base_url": client.base_url,
                        "username": settings.username,
                        "auth_file": str(auth_path),
                        "config_file": str(cfg_path),
                    }
                )
            else:
                click.echo(f"Logged in to {client.base_url} as {settings.username}")
        finally:
            await client.close()

    run_async(_do(), output_json=output_json)


# Register command groups & top-level console shortcuts
cli.add_command(send_cmd)
cli.add_command(config_cmd)
cli.add_command(project)
cli.add_command(node)
cli.add_command(link)
cli.add_command(console)
cli.add_command(file)
cli.add_command(script)
cli.add_command(template)
cli.add_command(drawing)
cli.add_command(compute)
cli.add_command(appliance)
cli.add_command(image)
cli.add_command(symbol)
cli.add_command(server)


def main():
    cli()
