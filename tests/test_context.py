"""Tests for stateless project/node/interface resolution."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from gns3ctl import context
from gns3ctl.exceptions import GNS3Error


def test_resolve_interface_qemu_and_dynamips():
    qemu_node = {
        "name": "IOSv1",
        "ports": [
            {"name": "GigabitEthernet0/0", "short_name": "Gi0/0", "adapter_number": 0, "port_number": 0},
            {"name": "GigabitEthernet0/1", "short_name": "Gi0/1", "adapter_number": 1, "port_number": 0},
            {"name": "Serial0/1", "short_name": "s0/1", "adapter_number": 2, "port_number": 1},
        ],
    }
    assert context.resolve_interface(qemu_node, "Gi0/1") == (1, 0)
    assert context.resolve_interface(qemu_node, "g0/1") == (1, 0)
    assert context.resolve_interface(qemu_node, "s0/1") == (2, 1)
    assert context.resolve_interface(qemu_node, "GigabitEthernet0/0") == (0, 0)

    switch = {
        "name": "SW1",
        "ports": [
            {"name": "Ethernet0", "short_name": "e0", "adapter_number": 0, "port_number": 0},
            {"name": "Ethernet3", "short_name": "e3", "adapter_number": 0, "port_number": 3},
        ],
    }
    assert context.resolve_interface(switch, "e3") == (0, 3)


def test_resolve_project_stateless_precedence(monkeypatch):
    client = AsyncMock()
    client.get_projects.return_value = [
        {"name": "ClosedLab", "project_id": "id-closed", "status": "closed"},
        {"name": "OpenLab", "project_id": "id-open", "status": "opened"},
        {"name": "OtherLab", "project_id": "id-other", "status": "opened"},
    ]

    # Explicit flag wins over env and auto
    monkeypatch.setenv("GNS3_PROJECT", "OtherLab")
    pid, src = asyncio.run(context.resolve_project_with_source(client, "OpenLab"))
    assert (pid, src) == ("id-open", "flag")

    # Env wins over auto
    pid, src = asyncio.run(context.resolve_project_with_source(client, None))
    assert (pid, src) == ("id-other", "env")

    # Multiple open without flag/env -> concise error
    monkeypatch.delenv("GNS3_PROJECT", raising=False)
    with pytest.raises(GNS3Error, match="Multiple open projects: OpenLab, OtherLab"):
        asyncio.run(context.resolve_project_with_source(client, None))

    # Exactly 1 open -> auto-select
    client.get_projects.return_value = [
        {"name": "ClosedLab", "project_id": "id-closed", "status": "closed"},
        {"name": "OpenLab", "project_id": "id-open", "status": "opened"},
    ]
    pid, src = asyncio.run(context.resolve_project_with_source(client, None))
    assert (pid, src) == ("id-open", "auto")

    # Zero open -> actionable error
    client.get_projects.return_value = [
        {"name": "ClosedLab", "project_id": "id-closed", "status": "closed"},
    ]
    with pytest.raises(GNS3Error, match="No open project"):
        asyncio.run(context.resolve_project_with_source(client, None))


def test_resolve_node_id_live():
    client = AsyncMock()
    client.get_nodes.return_value = [
        {"name": "R1", "node_id": "n1"},
        {"name": "Edge-R2", "node_id": "n2"},
        {"name": "Edge-R3", "node_id": "n3"},
    ]
    assert asyncio.run(context.resolve_node_id(client, "p1", "r1")) == "n1"
    assert asyncio.run(context.resolve_node_id(client, "p1", "r2")) == "n2"
    with pytest.raises(GNS3Error, match="Ambiguous node name"):
        asyncio.run(context.resolve_node_id(client, "p1", "Edge"))
    with pytest.raises(GNS3Error, match="not found"):
        asyncio.run(context.resolve_node_id(client, "p1", "Missing"))
