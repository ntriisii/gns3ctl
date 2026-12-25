"""WebSocket (/console/ws) and TCP console engine for GNS3 v3 nodes."""

from __future__ import annotations

import asyncio
import re
import ssl
import sys
import time
from typing import Iterable, List, Optional, Tuple

import websockets

from .client import GNS3Client
from .exceptions import GNS3Error

PROMPT_RE = re.compile(rb"(?:\r\n|\r|\n|^)[^\r\n]*[>#$%]\s*$")
TELNET_IAC_RE = re.compile(rb"\xff[\xfb-\xfe].|\xff\xfa.*?\xff\xf0", re.DOTALL)
ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07")
MORE_RE = re.compile(rb"--\s*More\s*--")
MORE_CLEAN_RE = re.compile(r"\s*--\s*More\s*--(?:\s|\x08)*")
INIT_DIALOG_RE = re.compile(
    rb"Would you like to enter the initial configuration dialog\?\s*\[yes/no\]:",
    re.IGNORECASE,
)
CONFIRM_ENTER_RE = re.compile(rb"\[confirm\]", re.IGNORECASE)
CONFIRM_YN_PATTERNS = [
    re.compile(rb"\[y/n\]", re.IGNORECASE),
    re.compile(rb"\(yes/no\)", re.IGNORECASE),
    re.compile(rb"\(y/n\)", re.IGNORECASE),
]
PRESS_RETURN_RE = re.compile(rb"Press RETURN to get started", re.IGNORECASE)


def parse_command_list(
    commands: Optional[str] = None,
    file_content: Optional[str] = None,
) -> List[str]:
    """Parse semicolon-separated or newline-separated commands."""
    raw_lines: List[str] = []
    if file_content is not None:
        raw_lines.extend(file_content.splitlines())
    if commands is not None:
        for line in commands.splitlines():
            raw_lines.extend(line.split(";"))
    result: List[str] = []
    for line in raw_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("!"):
            result.append(stripped)
    return result


class _ConsoleTransport:
    async def send(self, data: bytes) -> None:
        raise NotImplementedError

    async def recv(self, timeout: float) -> Optional[bytes]:
        raise NotImplementedError

    async def close(self) -> None:
        raise NotImplementedError


class _WebSocketTransport(_ConsoleTransport):
    def __init__(self, ws):
        self.ws = ws

    async def send(self, data: bytes) -> None:
        await self.ws.send(data.decode("utf-8", errors="replace"))

    async def recv(self, timeout: float) -> Optional[bytes]:
        try:
            msg = await asyncio.wait_for(self.ws.recv(), timeout=timeout)
        except asyncio.TimeoutError:
            return None
        except websockets.ConnectionClosed:
            return b""
        if isinstance(msg, str):
            return msg.encode("utf-8", errors="replace")
        return msg

    async def close(self) -> None:
        await self.ws.close()


class _TcpTransport(_ConsoleTransport):
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer

    async def send(self, data: bytes) -> None:
        self.writer.write(data)
        await self.writer.drain()

    async def recv(self, timeout: float) -> Optional[bytes]:
        try:
            return await asyncio.wait_for(self.reader.read(4096), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    async def close(self) -> None:
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except Exception:
            pass


def _is_ws_401(exc: Exception) -> bool:
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) == 401:
        return True
    status = getattr(exc, "status_code", None)
    if status == 401:
        return True
    return False


async def _open_transport(
    client: GNS3Client,
    project_id: str,
    node: dict,
    transport: str = "auto",
) -> _ConsoleTransport:
    await client._ensure_auth()
    node_id = node["node_id"]

    if transport in ("auto", "ws"):
        ssl_ctx = None
        if client.ws_base_url.startswith("wss://") and not client.verify_ssl:
            ssl_ctx = ssl.create_default_context()
            ssl_ctx.check_hostname = False
            ssl_ctx.verify_mode = ssl.CERT_NONE

        for attempt in range(2):
            ws_url = (
                f"{client.ws_base_url}/v3/projects/{project_id}/nodes/{node_id}"
                f"/console/ws?token={client.token}"
            )
            try:
                ws = await websockets.connect(
                    ws_url, ssl=ssl_ctx, open_timeout=10, close_timeout=2
                )
                return _WebSocketTransport(ws)
            except Exception as exc:
                if attempt == 0 and _is_ws_401(exc) and client.password is not None:
                    if await client.authenticate():
                        continue
                if transport == "ws":
                    raise GNS3Error(f"WebSocket console failed: {exc}") from exc
                break

    # Fallback / explicit TCP telnet
    port = node.get("console")
    ctype = node.get("console_type", "none")
    if not port or ctype != "telnet":
        raise GNS3Error(
            f"Node '{node.get('name', node_id)}' has no telnet console "
            f"(type={ctype}, port={port})."
        )
    host = node.get("console_host") or "127.0.0.1"
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(host, int(port)), timeout=10.0
    )
    return _TcpTransport(reader, writer)


def _strip_iac(data: bytes) -> bytes:
    return TELNET_IAC_RE.sub(b"", data)


def _clean_for_match(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def _clean_output(text: str) -> str:
    """Remove pager redraw artifacts from console output."""
    text = MORE_CLEAN_RE.sub("", text)
    # Remove standalone backspace-erased padding sequences left by IOS pager
    while "\x08" in text:
        new_text = re.sub(r"[^\x08\n]\x08", "", text)
        if new_text == text:
            text = text.replace("\x08", "")
            break
        text = new_text
    return text.strip()


async def _drain(t: _ConsoleTransport, idle: float = 0.5, max_wait: float = 2.0) -> bytes:
    buf = b""
    deadline = time.monotonic() + max_wait
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        chunk = await t.recv(min(idle, max(0.05, remaining)))
        if chunk is None:
            if buf.strip():
                break
            continue
        if chunk == b"":
            break
        buf += _strip_iac(chunk)
        if PROMPT_RE.search(_clean_for_match(buf[-256:])):
            break
    return buf


async def _wake_prompt(t: _ConsoleTransport) -> bytes:
    """Wake console, dismiss boot banners / initial config dialog, settle at prompt."""
    await t.send(b"\r")
    buf = await _drain(t, idle=0.6, max_wait=2.0)
    scan_pos = 0
    for _ in range(3):
        unscanned = _clean_for_match(buf[scan_pos:])
        if INIT_DIALOG_RE.search(unscanned):
            scan_pos = len(buf)
            await t.send(b"no\r")
            buf += await _drain(t, idle=0.6, max_wait=3.0)
        elif PRESS_RETURN_RE.search(unscanned):
            scan_pos = len(buf)
            await t.send(b"\r")
            buf += await _drain(t, idle=0.6, max_wait=2.0)
        else:
            break
    return buf


async def send_commands(
    client: GNS3Client,
    project_id: str,
    node_id: str,
    commands: Iterable[str],
    *,
    config_mode: bool = False,
    save: bool = False,
    no_pager: bool = False,
    per_cmd_timeout: float = 10.0,
    idle_settle: float = 0.35,
    no_prompt_idle: float = 2.5,
    transport: str = "auto",
) -> str:
    node = await client.get_node(project_id, node_id)
    if node.get("status") != "started":
        raise GNS3Error(
            f"Node '{node.get('name', node_id)}' is not started (status={node.get('status')})."
        )

    cmd_list = [c.strip() for c in commands if c and c.strip()]
    if config_mode:
        if not cmd_list or cmd_list[0].lower() not in ("conf t", "configure terminal"):
            cmd_list = ["configure terminal", *cmd_list]
        if cmd_list[-1].lower() not in ("end", "exit"):
            cmd_list.append("end")
        if save:
            cmd_list.append("write memory")

    t = await _open_transport(client, project_id, node, transport=transport)
    try:
        await _wake_prompt(t)

        if no_pager:
            await t.send(b"terminal length 0\r")
            await _drain(t, idle=0.25, max_wait=1.5)

        accumulated = b""
        for cmd in cmd_list:
            await t.send(cmd.encode("utf-8") + b"\r")
            cmd_start = time.monotonic()
            last_data_time = cmd_start
            buf = b""
            scan_pos = 0
            got_data = False

            while time.monotonic() - cmd_start < per_cmd_timeout:
                wait_for = idle_settle if got_data else min(1.5, per_cmd_timeout)
                chunk = await t.recv(wait_for)
                now = time.monotonic()

                if chunk is None:
                    if got_data and (now - last_data_time) >= no_prompt_idle:
                        break
                    continue
                if chunk == b"":
                    break

                cleaned = _strip_iac(chunk)
                if not cleaned:
                    continue

                got_data = True
                last_data_time = now
                buf += cleaned

                unscanned = _clean_for_match(buf[scan_pos:])

                if MORE_RE.search(unscanned):
                    scan_pos = len(buf)
                    await t.send(b" ")
                    continue

                if INIT_DIALOG_RE.search(unscanned):
                    scan_pos = len(buf)
                    await t.send(b"no\r")
                    continue

                if CONFIRM_ENTER_RE.search(unscanned):
                    scan_pos = len(buf)
                    await t.send(b"\r")
                    buf += await _drain(t, idle=idle_settle, max_wait=2.0)
                    last_data_time = time.monotonic()
                    if PROMPT_RE.search(_clean_for_match(buf[-256:])):
                        break
                    scan_pos = len(buf)
                    continue

                if any(p.search(unscanned) for p in CONFIRM_YN_PATTERNS):
                    scan_pos = len(buf)
                    await t.send(b"y\r")
                    buf += await _drain(t, idle=idle_settle, max_wait=2.0)
                    last_data_time = time.monotonic()
                    if PROMPT_RE.search(_clean_for_match(buf[-256:])):
                        break
                    scan_pos = len(buf)
                    continue

                if (b"\n" in buf or b"\r" in buf) and PROMPT_RE.search(
                    _clean_for_match(buf[-256:])
                ):
                    break

            accumulated += buf

        return _clean_output(accumulated.decode("utf-8", errors="replace"))
    finally:
        await t.close()


async def wait_for_console_ready(
    client: GNS3Client,
    project_id: str,
    node_id: str,
    timeout: float = 180.0,
    transport: str = "auto",
) -> Tuple[bool, str]:
    deadline = time.monotonic() + timeout
    last_status: Optional[str] = None
    node: dict = {}

    while time.monotonic() < deadline:
        node = await client.get_node(project_id, node_id)
        last_status = node.get("status")
        if last_status == "started":
            ctype = node.get("console_type", "none")
            if ctype not in ("telnet", "ssh"):
                return (
                    False,
                    f"console type '{ctype}' is not text-based (cannot probe prompt)",
                )
            break
        await asyncio.sleep(1.5)
    else:
        return (
            False,
            f"Node never reached 'started' within {timeout}s (last={last_status})",
        )

    attempts = 0
    while time.monotonic() < deadline:
        attempts += 1
        try:
            t = await _open_transport(client, project_id, node, transport=transport)
            try:
                buf = await _wake_prompt(t)
                if PROMPT_RE.search(_clean_for_match(buf[-256:])):
                    tail = buf.decode("utf-8", errors="ignore").strip()
                    return True, tail[-120:]
            finally:
                await t.close()
        except Exception:
            pass
        await asyncio.sleep(2.5)

    return (
        False,
        f"Console did not reach a stable prompt within {timeout}s (attempts={attempts})",
    )


async def attach_console(
    client: GNS3Client,
    project_id: str,
    node_id: str,
) -> None:
    """Interactive terminal attach over WebSocket /console/ws. Exit with Ctrl-]"""
    if not sys.stdin.isatty():
        raise GNS3Error("Interactive console attach requires a TTY stdin.")

    import termios
    import tty

    node = await client.get_node(project_id, node_id)
    if node.get("status") != "started":
        raise GNS3Error(f"Node '{node.get('name', node_id)}' is not started.")

    t = await _open_transport(client, project_id, node, transport="ws")
    stdin_fd = sys.stdin.fileno()
    old_attrs = termios.tcgetattr(stdin_fd)
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    print(
        f"Connected to {node.get('name', node_id)} via WebSocket console. "
        "Press Ctrl-] to detach.\r",
        flush=True,
    )

    try:
        tty.setraw(stdin_fd)

        def _on_stdin():
            data = (
                sys.stdin.buffer.read1(1024)
                if hasattr(sys.stdin.buffer, "read1")
                else sys.stdin.buffer.read(1)
            )
            if not data:
                stop_event.set()
                return
            if b"\x1d" in data:  # Ctrl-]
                stop_event.set()
                return
            asyncio.create_task(t.send(data))

        loop.add_reader(stdin_fd, _on_stdin)
        await t.send(b"\r\n")

        async def _reader():
            while not stop_event.is_set():
                chunk = await t.recv(0.2)
                if chunk == b"":
                    stop_event.set()
                    break
                if chunk:
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.buffer.flush()

        await asyncio.gather(_reader(), stop_event.wait(), return_exceptions=True)
    finally:
        try:
            loop.remove_reader(stdin_fd)
        except Exception:
            pass
        termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_attrs)
        await t.close()
        print("\nDetached.")
