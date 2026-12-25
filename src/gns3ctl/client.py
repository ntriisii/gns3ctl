"""Full async GNS3 v3 REST + WebSocket client."""

from __future__ import annotations

import json as _json
from typing import Any, Callable, Coroutine, Dict, List, Optional

import httpx

from .exceptions import (
    GNS3APIError,
    GNS3AuthError,
    GNS3ConnectionError,
    GNS3NotFoundError,
)

_DEFAULT_ADAPTERS: Dict[str, str] = {
    "c7200": "PA-2FE-TX",
    "c3600": "NM-1FE-TX",
    "c3725": "NM-1FE-TX",
    "c3745": "NM-1FE-TX",
    "c2691": "NM-1FE-TX",
    "c2600": "NM-1FE-TX",
}


def _extract_error_message(resp: httpx.Response) -> str:
    text = (resp.text or "").strip()
    if not text:
        return resp.reason_phrase or f"HTTP {resp.status_code}"
    try:
        data = _json.loads(text)
        if isinstance(data, dict):
            msg = data.get("message") or data.get("detail") or data.get("error")
            if msg:
                return str(msg)[:600]
    except Exception:
        pass
    return text[:600]


def _raise_for_status(resp: httpx.Response) -> None:
    if resp.is_success:
        return
    msg = _extract_error_message(resp)
    url = str(resp.request.url) if resp.request else ""
    if resp.status_code == 401:
        raise GNS3AuthError(f"Unauthorized ({msg}). Run 'gns3ctl login' or check credentials.")
    if resp.status_code == 404:
        raise GNS3NotFoundError(msg, url=url)
    raise GNS3APIError(resp.status_code, msg, url=url)


class GNS3Client:
    """Async client for GNS3 v3 controller API."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 3080,
        username: str = "admin",
        password: Optional[str] = "admin",
        use_https: bool = False,
        verify_ssl: bool = True,
        timeout: float = 30.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        scheme = "https" if use_https else "http"
        host_part = f"[{host}]" if ":" in host and not host.startswith("[") else host
        self.base_url = f"{scheme}://{host_part}:{port}" if host else ""
        self.username = username
        self.password = password
        self.token: Optional[str] = None
        self.is_connected: bool = False
        self.verify_ssl = verify_ssl
        self.timeout = timeout
        self.client = httpx.AsyncClient(
            timeout=timeout,
            verify=verify_ssl,
            transport=transport,
        )
        self.on_auth_success: Optional[Callable[[str, str, str], None]] = None

    @property
    def ws_base_url(self) -> str:
        if self.base_url.startswith("https://"):
            return "wss://" + self.base_url[len("https://"):]
        if self.base_url.startswith("http://"):
            return "ws://" + self.base_url[len("http://"):]
        return self.base_url

    def _conn_error(self, exc: Exception) -> GNS3ConnectionError:
        if isinstance(exc, httpx.TimeoutException):
            return GNS3ConnectionError(
                f"Request to GNS3 server at {self.base_url} timed out ({exc})."
            )
        return GNS3ConnectionError(
            f"Cannot connect to GNS3 server at {self.base_url}. "
            "Is gns3server running and reachable? (Check with 'gns3ctl doctor')"
        )

    async def authenticate_or_raise(self) -> str:
        """Authenticate and obtain a JWT access token, raising typed errors on failure."""
        if self.password is None:
            raise GNS3AuthError(
                f"Session expired or no password provided for user '{self.username}' at {self.base_url}. "
                "Run 'gns3ctl login' or set GNS3_PASSWORD."
            )

        try:
            resp = await self.client.post(
                f"{self.base_url}/v3/access/users/authenticate",
                json={"username": self.username, "password": self.password},
            )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
            self.is_connected = False
            raise self._conn_error(exc) from exc

        if resp.is_success:
            data = resp.json()
            self.token = data["access_token"]
            self.is_connected = True
            if self.on_auth_success:
                self.on_auth_success(self.base_url, self.token, self.username)
            return self.token

        self.is_connected = False
        if resp.status_code in (401, 403):
            raise GNS3AuthError(
                f"Authentication failed for '{self.username}' at {self.base_url}. "
                "Set GNS3_USERNAME/GNS3_PASSWORD or run 'gns3ctl login'."
            )
        raise GNS3APIError(resp.status_code, _extract_error_message(resp), url=str(resp.request.url))

    async def authenticate(self) -> bool:
        """Authenticate and obtain JWT token. Returns False on auth failure, raises on connection failure."""
        try:
            await self.authenticate_or_raise()
            return True
        except GNS3AuthError:
            return False

    def _headers(self) -> Dict[str, str]:
        if not self.token:
            raise GNS3AuthError(
                "Not authenticated. Set GNS3_USERNAME/GNS3_PASSWORD or run 'gns3ctl login'."
            )
        return {"Authorization": f"Bearer {self.token}"}

    async def _ensure_auth(self) -> None:
        if not self.token:
            await self.authenticate_or_raise()

    async def _req(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        content: Any = None,
        headers: Optional[Dict[str, str]] = None,
        files: Any = None,
        timeout: Optional[float] = None,
    ) -> httpx.Response:
        await self._ensure_auth()

        def _call() -> Coroutine[Any, Any, httpx.Response]:
            hdrs = {**self._headers(), **(headers or {})}
            kwargs: Dict[str, Any] = {"headers": hdrs}
            if json is not None:
                kwargs["json"] = json
            if content is not None:
                kwargs["content"] = content
            if files is not None:
                kwargs["files"] = files
            if timeout is not None:
                kwargs["timeout"] = timeout
            return self.client.request(method, f"{self.base_url}{path}", **kwargs)

        try:
            resp = await _call()
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
            raise self._conn_error(exc) from exc

        if resp.status_code == 401:
            if self.password is None:
                raise GNS3AuthError(
                    "Session expired. Run 'gns3ctl login' or set GNS3_PASSWORD."
                )
            await self.authenticate_or_raise()
            try:
                resp = await _call()
            except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
                raise self._conn_error(exc) from exc

        _raise_for_status(resp)
        return resp

    @staticmethod
    def _json_or_empty(resp: httpx.Response) -> Any:
        if resp.status_code == 204 or not resp.content:
            return {}
        return resp.json()

    # ------------------------------------------------------------------
    # Server
    # ------------------------------------------------------------------

    async def get_version(self) -> Dict[str, Any]:
        try:
            resp = await self.client.get(f"{self.base_url}/v3/version")
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
            raise self._conn_error(exc) from exc
        _raise_for_status(resp)
        return resp.json()

    async def get_statistics(self) -> Dict[str, Any]:
        return (await self._req("GET", "/v3/statistics")).json()

    async def reload_server(self) -> Dict[str, Any]:
        return self._json_or_empty(await self._req("POST", "/v3/reload", json={}))

    # ------------------------------------------------------------------
    # Projects
    # ------------------------------------------------------------------

    async def get_projects(self) -> List[Dict[str, Any]]:
        return (await self._req("GET", "/v3/projects")).json()

    async def get_project(self, project_id: str) -> Dict[str, Any]:
        return (await self._req("GET", f"/v3/projects/{project_id}")).json()

    async def create_project(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return (await self._req("POST", "/v3/projects", json=payload)).json()

    async def update_project(
        self, project_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return (
            await self._req("PUT", f"/v3/projects/{project_id}", json=payload)
        ).json()

    async def delete_project(self, project_id: str) -> None:
        await self._req("DELETE", f"/v3/projects/{project_id}")

    async def open_project(self, project_id: str) -> Dict[str, Any]:
        return self._json_or_empty(
            await self._req("POST", f"/v3/projects/{project_id}/open", json={})
        )

    async def close_project(self, project_id: str) -> Dict[str, Any]:
        return self._json_or_empty(
            await self._req("POST", f"/v3/projects/{project_id}/close", json={})
        )

    async def load_project(self, path: str) -> Dict[str, Any]:
        return (
            await self._req("POST", "/v3/projects/load", json={"path": path})
        ).json()

    async def duplicate_project(
        self, project_id: str, name: str, reset_mac_addresses: bool = False
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "name": name,
            "reset_mac_addresses": reset_mac_addresses,
        }
        return (
            await self._req(
                "POST", f"/v3/projects/{project_id}/duplicate", json=payload
            )
        ).json()

    async def export_project(self, project_id: str) -> bytes:
        resp = await self._req(
            "GET", f"/v3/projects/{project_id}/export", timeout=300.0
        )
        return resp.content

    async def import_project(
        self, project_id: str, data: bytes, filename: str = "project.gns3project"
    ) -> Dict[str, Any]:
        resp = await self._req(
            "POST",
            f"/v3/projects/{project_id}/import",
            files={"file": (filename, data, "application/octet-stream")},
            timeout=300.0,
        )
        return self._json_or_empty(resp)

    async def lock_project(self, project_id: str) -> None:
        await self._req("POST", f"/v3/projects/{project_id}/lock", json={})

    async def unlock_project(self, project_id: str) -> None:
        await self._req("POST", f"/v3/projects/{project_id}/unlock", json={})

    async def is_project_locked(self, project_id: str) -> bool:
        return bool(
            (await self._req("GET", f"/v3/projects/{project_id}/locked")).json()
        )

    async def get_project_stats(self, project_id: str) -> Dict[str, Any]:
        return (await self._req("GET", f"/v3/projects/{project_id}/stats")).json()

    async def get_project_file(self, project_id: str, file_path: str) -> str:
        return (
            await self._req("GET", f"/v3/projects/{project_id}/files/{file_path}")
        ).text

    async def write_project_file(
        self, project_id: str, file_path: str, content: str
    ) -> None:
        await self._req(
            "POST",
            f"/v3/projects/{project_id}/files/{file_path}",
            headers={"Content-Type": "text/plain"},
            content=content,
        )

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------

    async def get_snapshots(self, project_id: str) -> List[Dict[str, Any]]:
        return (
            await self._req("GET", f"/v3/projects/{project_id}/snapshots")
        ).json()

    async def create_snapshot(
        self, project_id: str, name: str, description: str = ""
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"name": name}
        if description:
            payload["description"] = description
        return (
            await self._req(
                "POST", f"/v3/projects/{project_id}/snapshots", json=payload
            )
        ).json()

    async def delete_snapshot(self, project_id: str, snapshot_id: str) -> None:
        await self._req(
            "DELETE", f"/v3/projects/{project_id}/snapshots/{snapshot_id}"
        )

    async def restore_snapshot(
        self, project_id: str, snapshot_id: str
    ) -> Dict[str, Any]:
        return self._json_or_empty(
            await self._req(
                "POST",
                f"/v3/projects/{project_id}/snapshots/{snapshot_id}/restore",
                json={},
            )
        )

    # ------------------------------------------------------------------
    # Nodes
    # ------------------------------------------------------------------

    async def get_nodes(self, project_id: str) -> List[Dict[str, Any]]:
        return (await self._req("GET", f"/v3/projects/{project_id}/nodes")).json()

    async def get_node(self, project_id: str, node_id: str) -> Dict[str, Any]:
        return (
            await self._req("GET", f"/v3/projects/{project_id}/nodes/{node_id}")
        ).json()

    async def create_node(
        self, project_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return (
            await self._req("POST", f"/v3/projects/{project_id}/nodes", json=payload)
        ).json()

    async def create_node_from_template(
        self, project_id: str, template_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return (
            await self._req(
                "POST",
                f"/v3/projects/{project_id}/templates/{template_id}",
                json=payload,
            )
        ).json()

    async def update_node(
        self, project_id: str, node_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return (
            await self._req(
                "PUT", f"/v3/projects/{project_id}/nodes/{node_id}", json=payload
            )
        ).json()

    async def delete_node(self, project_id: str, node_id: str) -> None:
        await self._req("DELETE", f"/v3/projects/{project_id}/nodes/{node_id}")

    async def duplicate_node(
        self, project_id: str, node_id: str, x: int = 0, y: int = 0, z: int = 1
    ) -> Dict[str, Any]:
        return (
            await self._req(
                "POST",
                f"/v3/projects/{project_id}/nodes/{node_id}/duplicate",
                json={"x": x, "y": y, "z": z},
            )
        ).json()

    async def start_node(self, project_id: str, node_id: str) -> Dict[str, Any]:
        return self._json_or_empty(
            await self._req(
                "POST", f"/v3/projects/{project_id}/nodes/{node_id}/start", json={}
            )
        )

    async def stop_node(self, project_id: str, node_id: str) -> Dict[str, Any]:
        return self._json_or_empty(
            await self._req(
                "POST", f"/v3/projects/{project_id}/nodes/{node_id}/stop", json={}
            )
        )

    async def suspend_node(self, project_id: str, node_id: str) -> Dict[str, Any]:
        return self._json_or_empty(
            await self._req(
                "POST", f"/v3/projects/{project_id}/nodes/{node_id}/suspend", json={}
            )
        )

    async def reload_node(self, project_id: str, node_id: str) -> Dict[str, Any]:
        return self._json_or_empty(
            await self._req(
                "POST", f"/v3/projects/{project_id}/nodes/{node_id}/reload", json={}
            )
        )

    async def start_all_nodes(self, project_id: str) -> None:
        await self._req("POST", f"/v3/projects/{project_id}/nodes/start", json={})

    async def stop_all_nodes(self, project_id: str) -> None:
        await self._req("POST", f"/v3/projects/{project_id}/nodes/stop", json={})

    async def suspend_all_nodes(self, project_id: str) -> None:
        await self._req("POST", f"/v3/projects/{project_id}/nodes/suspend", json={})

    async def reload_all_nodes(self, project_id: str) -> None:
        await self._req("POST", f"/v3/projects/{project_id}/nodes/reload", json={})

    async def reset_all_consoles(self, project_id: str) -> None:
        await self._req(
            "POST", f"/v3/projects/{project_id}/nodes/console/reset", json={}
        )

    async def reset_node_console(self, project_id: str, node_id: str) -> None:
        await self._req(
            "POST",
            f"/v3/projects/{project_id}/nodes/{node_id}/console/reset",
            json={},
        )

    async def isolate_node(self, project_id: str, node_id: str) -> None:
        await self._req(
            "POST", f"/v3/projects/{project_id}/nodes/{node_id}/isolate", json={}
        )

    async def unisolate_node(self, project_id: str, node_id: str) -> None:
        await self._req(
            "POST", f"/v3/projects/{project_id}/nodes/{node_id}/unisolate", json={}
        )

    async def get_node_links(
        self, project_id: str, node_id: str
    ) -> List[Dict[str, Any]]:
        return (
            await self._req(
                "GET", f"/v3/projects/{project_id}/nodes/{node_id}/links"
            )
        ).json()

    async def auto_idlepc(self, project_id: str, node_id: str) -> Dict[str, Any]:
        return (
            await self._req(
                "GET",
                f"/v3/projects/{project_id}/nodes/{node_id}/dynamips/auto_idlepc",
                timeout=120.0,
            )
        ).json()

    async def idlepc_proposals(self, project_id: str, node_id: str) -> List[str]:
        return (
            await self._req(
                "GET",
                f"/v3/projects/{project_id}/nodes/{node_id}/dynamips/idlepc_proposals",
                timeout=120.0,
            )
        ).json()

    async def list_node_files(
        self, project_id: str, node_id: str
    ) -> List[Dict[str, Any]]:
        return (
            await self._req(
                "GET", f"/v3/projects/{project_id}/nodes/{node_id}/files"
            )
        ).json()

    async def get_node_file(
        self, project_id: str, node_id: str, file_path: str
    ) -> str:
        return (
            await self._req(
                "GET", f"/v3/projects/{project_id}/nodes/{node_id}/files/{file_path}"
            )
        ).text

    async def write_node_file(
        self, project_id: str, node_id: str, file_path: str, content: str
    ) -> None:
        await self._req(
            "POST",
            f"/v3/projects/{project_id}/nodes/{node_id}/files/{file_path}",
            headers={"Content-Type": "text/plain"},
            content=content,
        )

    # ------------------------------------------------------------------
    # Links & Captures
    # ------------------------------------------------------------------

    async def get_links(self, project_id: str) -> List[Dict[str, Any]]:
        return (await self._req("GET", f"/v3/projects/{project_id}/links")).json()

    async def get_link(self, project_id: str, link_id: str) -> Dict[str, Any]:
        return (
            await self._req("GET", f"/v3/projects/{project_id}/links/{link_id}")
        ).json()

    async def ensure_node_adapter(
        self, project_id: str, node_id: str, adapter_number: int
    ) -> None:
        if adapter_number <= 0:
            return
        try:
            node = await self.get_node(project_id, node_id)
        except Exception:
            return
        if node.get("node_type") != "dynamips":
            return
        props = node.get("properties") or {}
        slot_key = f"slot{adapter_number}"
        if props.get(slot_key):
            return
        chassis = props.get("chassis") or props.get("platform") or ""
        adapter = _DEFAULT_ADAPTERS.get(chassis, "PA-2FE-TX")
        try:
            await self.update_node(
                project_id, node_id, {"properties": {slot_key: adapter}}
            )
        except Exception:
            pass

    async def create_link(
        self, project_id: str, link_spec: Dict[str, Any]
    ) -> Dict[str, Any]:
        for ep in link_spec.get("nodes", []):
            adapter_num = ep.get("adapter_number", 0)
            if adapter_num > 0:
                await self.ensure_node_adapter(
                    project_id, ep["node_id"], adapter_num
                )
        return (
            await self._req(
                "POST", f"/v3/projects/{project_id}/links", json=link_spec
            )
        ).json()

    async def update_link(
        self, project_id: str, link_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return (
            await self._req(
                "PUT", f"/v3/projects/{project_id}/links/{link_id}", json=payload
            )
        ).json()

    async def delete_link(self, project_id: str, link_id: str) -> None:
        await self._req("DELETE", f"/v3/projects/{project_id}/links/{link_id}")

    async def reset_link(self, project_id: str, link_id: str) -> None:
        await self._req(
            "POST", f"/v3/projects/{project_id}/links/{link_id}/reset", json={}
        )

    async def get_link_filters(
        self, project_id: str, link_id: str
    ) -> List[Dict[str, Any]]:
        return (
            await self._req(
                "GET",
                f"/v3/projects/{project_id}/links/{link_id}/available_filters",
            )
        ).json()

    async def start_capture(
        self,
        project_id: str,
        link_id: str,
        data_link_type: str = "DLT_EN10MB",
        capture_file_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "data_link_type": data_link_type,
            "wireshark": False,
        }
        if capture_file_name:
            payload["capture_file_name"] = capture_file_name
        return self._json_or_empty(
            await self._req(
                "POST",
                f"/v3/projects/{project_id}/links/{link_id}/capture/start",
                json=payload,
            )
        )

    async def stop_capture(self, project_id: str, link_id: str) -> Dict[str, Any]:
        return self._json_or_empty(
            await self._req(
                "POST",
                f"/v3/projects/{project_id}/links/{link_id}/capture/stop",
                json={},
            )
        )

    async def download_capture(self, project_id: str, link_id: str) -> bytes:
        resp = await self._req(
            "GET",
            f"/v3/projects/{project_id}/links/{link_id}/capture/file",
            timeout=120.0,
        )
        return resp.content

    # ------------------------------------------------------------------
    # Templates
    # ------------------------------------------------------------------

    async def get_templates(self) -> List[Dict[str, Any]]:
        return (await self._req("GET", "/v3/templates")).json()

    async def get_template(self, template_id: str) -> Dict[str, Any]:
        return (await self._req("GET", f"/v3/templates/{template_id}")).json()

    async def create_template(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return (await self._req("POST", "/v3/templates", json=payload)).json()

    async def update_template(
        self, template_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return (
            await self._req("PUT", f"/v3/templates/{template_id}", json=payload)
        ).json()

    async def delete_template(self, template_id: str) -> None:
        await self._req("DELETE", f"/v3/templates/{template_id}")

    async def duplicate_template(self, template_id: str) -> Dict[str, Any]:
        return (
            await self._req("POST", f"/v3/templates/{template_id}/duplicate", json={})
        ).json()

    # ------------------------------------------------------------------
    # Drawings
    # ------------------------------------------------------------------

    async def get_drawings(self, project_id: str) -> List[Dict[str, Any]]:
        return (
            await self._req("GET", f"/v3/projects/{project_id}/drawings")
        ).json()

    async def get_drawing(
        self, project_id: str, drawing_id: str
    ) -> Dict[str, Any]:
        return (
            await self._req(
                "GET", f"/v3/projects/{project_id}/drawings/{drawing_id}"
            )
        ).json()

    async def create_drawing(
        self, project_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return (
            await self._req(
                "POST", f"/v3/projects/{project_id}/drawings", json=payload
            )
        ).json()

    async def update_drawing(
        self, project_id: str, drawing_id: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        return (
            await self._req(
                "PUT",
                f"/v3/projects/{project_id}/drawings/{drawing_id}",
                json=payload,
            )
        ).json()

    async def delete_drawing(self, project_id: str, drawing_id: str) -> None:
        await self._req(
            "DELETE", f"/v3/projects/{project_id}/drawings/{drawing_id}"
        )

    # ------------------------------------------------------------------
    # Computes, Appliances, Images, Symbols
    # ------------------------------------------------------------------

    async def get_computes(self) -> List[Dict[str, Any]]:
        return (await self._req("GET", "/v3/computes")).json()

    async def get_compute(self, compute_id: str) -> Dict[str, Any]:
        return (await self._req("GET", f"/v3/computes/{compute_id}")).json()

    async def get_docker_images(self, compute_id: str) -> List[Dict[str, Any]]:
        return (
            await self._req("GET", f"/v3/computes/{compute_id}/docker/images")
        ).json()

    async def get_vbox_vms(self, compute_id: str) -> List[Dict[str, Any]]:
        return (
            await self._req("GET", f"/v3/computes/{compute_id}/virtualbox/vms")
        ).json()

    async def get_vmware_vms(self, compute_id: str) -> List[Dict[str, Any]]:
        return (
            await self._req("GET", f"/v3/computes/{compute_id}/vmware/vms")
        ).json()

    async def get_appliances(self) -> List[Dict[str, Any]]:
        return (await self._req("GET", "/v3/appliances")).json()

    async def get_appliance(self, appliance_id: str) -> Dict[str, Any]:
        return (await self._req("GET", f"/v3/appliances/{appliance_id}")).json()

    async def get_images(self) -> List[Dict[str, Any]]:
        return (await self._req("GET", "/v3/images")).json()

    async def delete_image(self, image_path: str) -> None:
        await self._req("DELETE", f"/v3/images/{image_path}")

    async def get_symbols(self) -> List[Dict[str, Any]]:
        return (await self._req("GET", "/v3/symbols")).json()

    async def get_default_symbols(self) -> Dict[str, Any]:
        return (await self._req("GET", "/v3/symbols/default_symbols")).json()

    async def close(self) -> None:
        await self.client.aclose()

    async def __aenter__(self) -> "GNS3Client":
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()
