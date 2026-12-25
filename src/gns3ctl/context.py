"""Live stateless name/interface resolution for GNS3 v3 resources."""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple

from .client import GNS3Client
from .exceptions import GNS3Error

UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

_IFACE_PAIR_RE = re.compile(r"^([a-zA-Z-]*)\s*(\d+)/(\d+)\s*$")
_IFACE_SINGLE_RE = re.compile(r"(\d+)\s*$")


def is_uuid(value: str) -> bool:
    return bool(UUID_RE.match(value.strip()))


async def _resolve_project_ident(client: GNS3Client, project_ident: str) -> str:
    if is_uuid(project_ident):
        return project_ident

    projects = await client.get_projects()
    lower = project_ident.lower()
    for p in projects:
        if p.get("name", "").lower() == lower:
            return p["project_id"]

    matches = [p for p in projects if lower in p.get("name", "").lower()]
    if len(matches) == 1:
        return matches[0]["project_id"]
    if len(matches) > 1:
        names = ", ".join(p["name"] for p in matches)
        raise GNS3Error(
            f"Ambiguous project name '{project_ident}', matches: {names}"
        )
    raise GNS3Error(f"Project '{project_ident}' not found.")


async def resolve_project_with_source(
    client: GNS3Client,
    project_ident: Optional[str] = None,
) -> Tuple[str, str]:
    """Resolve a project ID statelessly and report its source.

    Precedence:
      1. explicit flag/arg ("flag")
      2. GNS3_PROJECT env var ("env")
      3. sole open project on server ("auto")
    """
    if project_ident:
        return await _resolve_project_ident(client, project_ident), "flag"

    env_proj = os.environ.get("GNS3_PROJECT", "").strip()
    if env_proj:
        return await _resolve_project_ident(client, env_proj), "env"

    projects = await client.get_projects()
    opened = [p for p in projects if p.get("status") == "opened"]
    if len(opened) == 1:
        return opened[0]["project_id"], "auto"
    if len(opened) > 1:
        names = ", ".join(sorted(p.get("name", "") for p in opened))
        raise GNS3Error(
            f"Multiple open projects: {names}. Pass -p <name> or set GNS3_PROJECT."
        )
    raise GNS3Error(
        "No open project. Open one with 'gns3ctl project open <name>' or pass -p <name>."
    )


async def resolve_project_id(
    client: GNS3Client,
    project_ident: Optional[str] = None,
) -> str:
    pid, _ = await resolve_project_with_source(client, project_ident)
    return pid


def match_node_in_list(
    nodes: List[Dict[str, Any]],
    node_ident: str,
    project_id: str,
) -> str:
    """Resolve a node name against an already-fetched node list."""
    lower = node_ident.lower()
    for n in nodes:
        if n.get("name", "").lower() == lower:
            return n["node_id"]

    matches = [n for n in nodes if lower in n.get("name", "").lower()]
    if len(matches) == 1:
        return matches[0]["node_id"]
    if len(matches) > 1:
        names = ", ".join(n["name"] for n in matches)
        raise GNS3Error(f"Ambiguous node name '{node_ident}', matches: {names}")
    raise GNS3Error(f"Node '{node_ident}' not found in project {project_id}.")


async def resolve_node_id(
    client: GNS3Client,
    project_id: str,
    node_ident: str,
) -> str:
    if not node_ident:
        raise GNS3Error("Node ID or name is required.")
    if is_uuid(node_ident):
        return node_ident
    remote_nodes = await client.get_nodes(project_id)
    return match_node_in_list(remote_nodes, node_ident, project_id)


async def resolve_template_id(client: GNS3Client, template_ident: str) -> str:
    if is_uuid(template_ident):
        return template_ident
    templates = await client.get_templates()
    lower = template_ident.lower()
    for t in templates:
        if t.get("name", "").lower() == lower:
            return t["template_id"]
    matches = [t for t in templates if lower in t.get("name", "").lower()]
    if len(matches) == 1:
        return matches[0]["template_id"]
    if len(matches) > 1:
        names = ", ".join(t["name"] for t in matches)
        raise GNS3Error(
            f"Ambiguous template name '{template_ident}', matches: {names}"
        )
    raise GNS3Error(f"Template '{template_ident}' not found.")


async def resolve_snapshot_id(
    client: GNS3Client, project_id: str, snapshot_ident: str
) -> str:
    if is_uuid(snapshot_ident):
        return snapshot_ident
    snaps = await client.get_snapshots(project_id)
    lower = snapshot_ident.lower()
    for s in snaps:
        if s.get("name", "").lower() == lower:
            return s["snapshot_id"]
    matches = [s for s in snaps if lower in s.get("name", "").lower()]
    if len(matches) == 1:
        return matches[0]["snapshot_id"]
    if len(matches) > 1:
        names = ", ".join(s["name"] for s in matches)
        raise GNS3Error(
            f"Ambiguous snapshot name '{snapshot_ident}', matches: {names}"
        )
    raise GNS3Error(f"Snapshot '{snapshot_ident}' not found.")


def _prefix_matches(spec_prefix: str, port_label: str) -> bool:
    if not spec_prefix:
        return True
    p = port_label.strip().lower()
    sp = spec_prefix.strip().lower()
    if not p:
        return False
    return p.startswith(sp) or sp[0] == p[0]


def resolve_interface(node: Dict[str, Any], spec: str) -> Tuple[int, int]:
    """Resolve an interface specification using the node's actual ports first,
    then falling back to '<adapter>/<port>' or single port index parsing.

    Handles QEMU/IOSv/CSR1000v layouts where e.g. Gi0/1 maps to adapter_number=1, port_number=0.
    """
    raw = spec.strip()
    lower = raw.lower()
    ports = node.get("ports") or []

    # 1. Exact match on port short_name or name
    for p in ports:
        if (p.get("short_name") or "").lower() == lower or (
            p.get("name") or ""
        ).lower() == lower:
            return int(p["adapter_number"]), int(p["port_number"])

    # 2. Match '<prefix><a/b>' against actual ports first (with prefix preference)
    m_pair = _IFACE_PAIR_RE.match(raw)
    if m_pair:
        spec_prefix, num_a, num_b = m_pair.group(1), int(m_pair.group(2)), int(m_pair.group(3))
        suffix = f"{num_a}/{num_b}"
        suffix_re = re.compile(rf"(?<!\d){re.escape(suffix)}\s*$")

        prefix_hits = []
        any_hits = []
        for p in ports:
            sname = p.get("short_name") or ""
            fname = p.get("name") or ""
            if suffix_re.search(sname) or suffix_re.search(fname):
                any_hits.append(p)
                if _prefix_matches(spec_prefix, sname) or _prefix_matches(spec_prefix, fname):
                    prefix_hits.append(p)

        if len(prefix_hits) == 1:
            return int(prefix_hits[0]["adapter_number"]), int(prefix_hits[0]["port_number"])
        if len(any_hits) == 1:
            return int(any_hits[0]["adapter_number"]), int(any_hits[0]["port_number"])
        if len(prefix_hits) > 1:
            return int(prefix_hits[0]["adapter_number"]), int(prefix_hits[0]["port_number"])

        return num_a, num_b

    # 3. Single number (e.g., "eth0", "e0", "0", "1" for VPCS/Docker/Switch)
    m_single = _IFACE_SINGLE_RE.search(raw)
    if m_single:
        idx = int(m_single.group(1))
        for p in ports:
            if p.get("adapter_number") == idx and p.get("port_number") == 0:
                return idx, 0
        for p in ports:
            if p.get("adapter_number") == 0 and p.get("port_number") == idx:
                return 0, idx
        return 0, idx

    raise GNS3Error(
        f"Cannot resolve interface '{spec}' on node '{node.get('name', node.get('node_id'))}'."
    )


async def resolve_link_id(
    client: GNS3Client,
    project_id: str,
    link_ident: str,
) -> str:
    """Resolve a link by UUID or '<node>:<interface>' (e.g. 'R1:f0/0')."""
    if is_uuid(link_ident):
        return link_ident
    if ":" not in link_ident:
        raise GNS3Error(
            f"Link '{link_ident}' must be a UUID or '<node>:<interface>' (e.g. 'R1:f0/0')."
        )
    node_part, int_part = link_ident.split(":", 1)
    nid = await resolve_node_id(client, project_id, node_part.strip())
    node = await client.get_node(project_id, nid)
    adapter, port = resolve_interface(node, int_part.strip())
    for lk in await client.get_node_links(project_id, nid):
        for ep in lk.get("nodes", []):
            if (
                ep.get("node_id") == nid
                and ep.get("adapter_number") == adapter
                and ep.get("port_number") == port
            ):
                return lk["link_id"]
    raise GNS3Error(f"No link found on {link_ident}.")
