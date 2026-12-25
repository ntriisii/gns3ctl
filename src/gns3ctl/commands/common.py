"""Shared Click decorators, client factory, error handling, and node resolution."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

import click
import httpx

from ..auth import load_auth, save_auth
from ..client import GNS3Client
from ..config import Settings, resolve_settings
from ..context import is_uuid, match_node_in_list, resolve_project_with_source
from ..exceptions import GNS3APIError, GNS3AuthError, GNS3ConnectionError, GNS3Error, GNS3NotFoundError
from ..formatting import emit_error


def _parse_kv(items: Tuple[str, ...]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for item in items:
        if "=" not in item:
            raise click.BadParameter(f"Expected key=value, got '{item}'")
        k, v = item.split("=", 1)
        k = k.strip()
        v_str = v.strip()
        if v_str.lower() == "true":
            val: Any = True
        elif v_str.lower() == "false":
            val = False
        elif v_str.lower() == "null":
            val = None
        else:
            try:
                val = int(v_str)
            except ValueError:
                try:
                    val = float(v_str)
                except ValueError:
                    if (v_str.startswith("{") and v_str.endswith("}")) or (
                        v_str.startswith("[") and v_str.endswith("]")
                    ):
                        try:
                            val = json.loads(v_str)
                        except Exception:
                            val = v_str
                    else:
                        val = v_str
        out[k] = val
    return out


def _store_meta(key: str) -> Callable:
    def _cb(ctx: click.Context, _param: click.Parameter, value: Any) -> None:
        if value is not None:
            ctx.meta[key] = value

    return _cb


def conn_opts(func: Callable) -> Callable:
    """Attach connection options (all default None so precedence works cleanly)."""
    opts = [
        click.option(
            "--api-timeout",
            type=float,
            default=None,
            expose_value=False,
            callback=_store_meta("api_timeout"),
            help="HTTP API request timeout in seconds",
        ),
        click.option(
            "--verify-ssl/--no-verify-ssl",
            default=None,
            expose_value=False,
            callback=_store_meta("verify_ssl"),
            help="Verify TLS certificates",
        ),
        click.option(
            "--use-https/--no-use-https",
            default=None,
            expose_value=False,
            callback=_store_meta("use_https"),
            help="Use HTTPS",
        ),
        click.option(
            "--password",
            default=None,
            expose_value=False,
            callback=_store_meta("password"),
            help="GNS3 password",
        ),
        click.option(
            "--username",
            "-u",
            default=None,
            expose_value=False,
            callback=_store_meta("username"),
            help="GNS3 username",
        ),
        click.option(
            "--port",
            type=int,
            default=None,
            expose_value=False,
            callback=_store_meta("port"),
            help="GNS3 server port",
        ),
        click.option(
            "--host",
            default=None,
            expose_value=False,
            callback=_store_meta("host"),
            help="GNS3 server host",
        ),
        click.option(
            "--url",
            default=None,
            expose_value=False,
            callback=_store_meta("url"),
            help="GNS3 server URL (e.g. http://localhost:3080)",
        ),
    ]
    for opt in opts:
        func = opt(func)
    return func


def json_opt(func: Callable) -> Callable:
    return click.option(
        "--json",
        "output_json",
        is_flag=True,
        default=False,
        help="Output machine-readable JSON",
    )(func)


def project_opt(func: Callable) -> Callable:
    return click.option(
        "-p",
        "--project",
        "--project-id",
        "project_id",
        default=None,
        help="Project name or UUID (defaults to GNS3_PROJECT or sole open project)",
    )(func)


def is_json_output(output_json: bool = False) -> bool:
    if output_json:
        return True
    click_ctx = click.get_current_context(silent=True)
    return bool(click_ctx and click_ctx.meta.get("json"))


def current_settings(project_override: Optional[str] = None) -> Settings:
    click_ctx = click.get_current_context(silent=True)
    meta = click_ctx.meta if click_ctx else {}
    return resolve_settings(
        url=meta.get("url"),
        host=meta.get("host"),
        port=meta.get("port"),
        username=meta.get("username"),
        password=meta.get("password"),
        use_https=meta.get("use_https"),
        verify_ssl=meta.get("verify_ssl"),
        timeout=meta.get("api_timeout"),
        project=project_override if project_override is not None else meta.get("project"),
    )


async def make_client(*, require_auth: bool = True) -> GNS3Client:
    settings = current_settings()
    cached = load_auth()
    active_pw = settings.password

    use_cached_token = False
    if cached and cached.base_url == settings.base_url and cached.username == settings.username:
        use_cached_token = True
        if not settings.password_explicit and cached.password is not None:
            active_pw = cached.password

    client = GNS3Client(
        host=settings.host,
        port=settings.port,
        username=settings.username,
        password=active_pw,
        use_https=settings.use_https,
        verify_ssl=settings.verify_ssl,
        timeout=settings.timeout,
    )

    if use_cached_token and cached is not None:
        client.token = cached.token
        client.is_connected = True
        client.on_auth_success = lambda bu, tok, usr: save_auth(bu, tok, usr, password=None)
        return client

    client.on_auth_success = lambda bu, tok, usr: save_auth(bu, tok, usr, password=None)
    if require_auth:
        await client.authenticate_or_raise()
    return client


async def resolve_project_for_cmd(
    client: GNS3Client,
    project_ident: Optional[str] = None,
) -> Tuple[str, str]:
    """Resolve project ID using subcommand -p > global -p > GNS3_PROJECT > sole open project."""
    effective = project_ident
    if effective is None:
        click_ctx = click.get_current_context(silent=True)
        if click_ctx and click_ctx.meta.get("project"):
            effective = str(click_ctx.meta["project"])
    return await resolve_project_with_source(client, effective)


def run_async(coro, *, output_json: bool = False):
    as_json = is_json_output(output_json)
    try:
        return asyncio.run(coro)
    except KeyboardInterrupt:
        sys.exit(130)
    except (GNS3ConnectionError, GNS3AuthError) as exc:
        emit_error(str(exc), as_json=as_json)
    except GNS3NotFoundError as exc:
        emit_error(exc.message, as_json=as_json)
    except GNS3APIError as exc:
        extra = {"status_code": exc.status_code, "url": exc.url} if as_json else None
        emit_error(str(exc), as_json=as_json, extra=extra)
    except GNS3Error as exc:
        emit_error(str(exc), as_json=as_json)
    except ValueError as exc:
        emit_error(str(exc), as_json=as_json)
    except httpx.HTTPStatusError as exc:
        emit_error(
            f"HTTP {exc.response.status_code}: {exc.response.text[:400]}",
            as_json=as_json,
        )
    except Exception as exc:
        emit_error(str(exc), as_json=as_json)


async def resolve_target_nodes(
    client: GNS3Client,
    project_id: str,
    node_spec: Optional[str],
    all_nodes: bool,
    *,
    started_text_only: bool = False,
) -> List[Tuple[str, str]]:
    """Return list of (node_name, node_id) tuples in a single API call."""
    if all_nodes:
        nodes = await client.get_nodes(project_id)
        out: List[Tuple[str, str]] = []
        for n in sorted(nodes, key=lambda item: item.get("name", "")):
            if started_text_only:
                if n.get("status") != "started":
                    continue
                if n.get("console_type") not in ("telnet", "ssh"):
                    continue
            out.append((n["name"], n["node_id"]))
        return out
    if not node_spec:
        raise GNS3Error("Node name/ID is required (or pass --all).")

    idents = [s.strip() for s in node_spec.split(",") if s.strip()]
    needs_lookup = any(not is_uuid(ident) for ident in idents)
    remote_nodes = await client.get_nodes(project_id) if needs_lookup else []

    out = []
    for ident in idents:
        if is_uuid(ident):
            out.append((ident, ident))
        else:
            nid = match_node_in_list(remote_nodes, ident, project_id)
            out.append((ident, nid))
    return out
