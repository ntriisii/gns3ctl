"""Tests for GNS3Client using httpx.MockTransport."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from gns3ctl.client import GNS3Client
from gns3ctl.exceptions import (
    GNS3APIError,
    GNS3AuthError,
    GNS3ConnectionError,
    GNS3NotFoundError,
)


def test_client_authenticate_endpoint():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/v3/access/users/authenticate":
            return httpx.Response(404, json={"message": "Not found"})
        return httpx.Response(500)

    async def _run():
        async with GNS3Client(transport=httpx.MockTransport(handler)) as c:
            with pytest.raises(GNS3APIError) as exc_info:
                await c.authenticate_or_raise()
            assert exc_info.value.status_code == 404

    asyncio.run(_run())
    assert calls == ["/v3/access/users/authenticate"]


def test_client_401_auto_refresh():
    state = {"auth_calls": 0, "proj_calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v3/access/users/authenticate":
            state["auth_calls"] += 1
            return httpx.Response(200, json={"access_token": f"tok-{state['auth_calls']}"})
        if request.url.path == "/v3/projects":
            state["proj_calls"] += 1
            if request.headers.get("Authorization") == "Bearer stale":
                return httpx.Response(401, json={"message": "expired"})
            return httpx.Response(200, json=[{"name": "Lab", "project_id": "p1"}])
        return httpx.Response(404)

    async def _run():
        async with GNS3Client(transport=httpx.MockTransport(handler)) as c:
            c.token = "stale"
            projects = await c.get_projects()
            assert projects[0]["name"] == "Lab"

    asyncio.run(_run())
    assert state["auth_calls"] == 1
    assert state["proj_calls"] == 2


def test_client_typed_errors():
    def conn_fail(_request: httpx.Request):
        raise httpx.ConnectError("refused")

    async def _run_conn():
        async with GNS3Client(transport=httpx.MockTransport(conn_fail)) as c:
            with pytest.raises(GNS3ConnectionError, match="Cannot connect"):
                await c.get_version()

    asyncio.run(_run_conn())

    def auth_fail(_request: httpx.Request):
        return httpx.Response(401, json={"message": "bad creds"})

    async def _run_auth():
        async with GNS3Client(transport=httpx.MockTransport(auth_fail)) as c:
            with pytest.raises(GNS3AuthError, match="Authentication failed"):
                await c.authenticate_or_raise()

    asyncio.run(_run_auth())

    def not_found(_request: httpx.Request):
        return httpx.Response(404, json={"message": "missing project"})

    async def _run_404():
        async with GNS3Client(transport=httpx.MockTransport(not_found)) as c:
            c.token = "ok"
            with pytest.raises(GNS3NotFoundError, match="missing project"):
                await c.get_project("bad-id")

    asyncio.run(_run_404())

    def server_err(_request: httpx.Request):
        return httpx.Response(500, json={"message": "boom"})

    async def _run_500():
        async with GNS3Client(transport=httpx.MockTransport(server_err)) as c:
            c.token = "ok"
            with pytest.raises(GNS3APIError) as exc_info:
                await c.get_projects()
            assert exc_info.value.status_code == 500

    asyncio.run(_run_500())
