"""Tests for console engine (pagination, confirmations, ANSI, slow commands, WS 401)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from gns3ctl.console import _ConsoleTransport, parse_command_list, send_commands


class FakeTransport(_ConsoleTransport):
    def __init__(self, script):
        """script: dict mapping command prefix bytes -> list of chunks (bytes or None)."""
        self.script = script
        self.sent = []
        self.queue = asyncio.Queue()

    async def send(self, data: bytes) -> None:
        self.sent.append(data)
        key = data.strip()
        if data == b" ":
            items = self.script.get(b"<SPACE>", [])
        else:
            items = self.script.get(key, [])
        for item in items:
            await self.queue.put(item)

    async def recv(self, timeout: float):
        try:
            return await asyncio.wait_for(self.queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    async def close(self) -> None:
        pass


def test_parse_command_list():
    cmds = parse_command_list("int f0/0;ip add 1.1.1.1 255.255.255.0\n! comment\nno shut")
    assert cmds == ["int f0/0", "ip add 1.1.1.1 255.255.255.0", "no shut"]


def test_send_commands_pagination_no_loop_and_strips_more():
    fake = FakeTransport(
        {
            b"": [b"\r\nR1#"],
            b"show running-config": [b"line1\r\n --More-- "],
            b"<SPACE>": [b"\x08\x08\x08\x08\x08\x08\x08\x08\x08line2\r\nR1#"],
        }
    )
    client = AsyncMock()
    client.get_node.return_value = {"name": "R1", "node_id": "n1", "status": "started"}

    with patch("gns3ctl.console._open_transport", return_value=fake):
        out = asyncio.run(send_commands(client, "p1", "n1", ["show running-config"]))

    assert fake.sent.count(b" ") == 1
    assert "--More--" not in out
    assert "line1" in out and "line2" in out


def test_send_commands_confirm_enter_and_config_save():
    fake = FakeTransport(
        {
            b"": [b"\r\nR1#"],
            b"configure terminal": [b"Enter config\r\nR1(config)#"],
            b"hostname R1": [b"R1(config)#"],
            b"end": [b"R1#"],
            b"write memory": [b"Overwrite the previous NVRAM configuration?[confirm]"],
        }
    )
    # Override send so Enter confirmation responds with [OK] + prompt
    orig_send = fake.send

    async def _send(data: bytes):
        if data == b"\r" and b"write memory\r" in fake.sent:
            fake.sent.append(data)
            await fake.queue.put(b"\r\nBuilding configuration...\r\n[OK]\r\n\x1b[32mR1#\x1b[0m")
            return
        await orig_send(data)

    fake.send = _send
    client = AsyncMock()
    client.get_node.return_value = {"name": "R1", "node_id": "n1", "status": "started"}

    with patch("gns3ctl.console._open_transport", return_value=fake):
        out = asyncio.run(
            send_commands(client, "p1", "n1", ["hostname R1"], config_mode=True, save=True)
        )

    assert b"configure terminal\r" in fake.sent
    assert b"end\r" in fake.sent
    assert b"write memory\r" in fake.sent
    assert b"y\r" not in fake.sent
    assert b"y\r\n" not in fake.sent
    assert "[OK]" in out


def test_send_commands_yn_prompt_sends_y():
    fake = FakeTransport(
        {
            b"": [b"\r\nR1#"],
            b"erase nvram": [b"Proceed? [y/n]"],
            b"y": [b"\r\nDone\r\nR1#"],
        }
    )
    client = AsyncMock()
    client.get_node.return_value = {"name": "R1", "node_id": "n1", "status": "started"}

    with patch("gns3ctl.console._open_transport", return_value=fake):
        out = asyncio.run(send_commands(client, "p1", "n1", ["erase nvram"]))

    assert fake.sent.count(b"y\r") == 1
    assert "Done" in out


def test_send_commands_waits_for_slow_command():
    class DelayedTransport(FakeTransport):
        async def send(self, data: bytes) -> None:
            self.sent.append(data)
            if data.strip() == b"":
                await self.queue.put(b"\r\nR1#")
            elif data.strip() == b"ping 1.1.1.1":
                await self.queue.put(b"Sending 5 ICMP Echos:\r\n")

                async def _later():
                    await asyncio.sleep(0.2)
                    await self.queue.put(b"!!!!!\r\nSuccess rate is 100 percent\r\nR1#")

                asyncio.create_task(_later())

    fake = DelayedTransport({})
    client = AsyncMock()
    client.get_node.return_value = {"name": "R1", "node_id": "n1", "status": "started"}

    with patch("gns3ctl.console._open_transport", return_value=fake):
        out = asyncio.run(
            send_commands(
                client,
                "p1",
                "n1",
                ["ping 1.1.1.1"],
                idle_settle=0.05,
                no_prompt_idle=1.0,
                per_cmd_timeout=3.0,
            )
        )
    assert "Success rate is 100 percent" in out


def test_open_transport_ws_401_refreshes_token():
    from gns3ctl.console import _open_transport

    class Dummy401(Exception):
        status_code = 401

    ws_mock = AsyncMock()
    client = MagicMock()
    client.ws_base_url = "ws://localhost:3080"
    client.verify_ssl = True
    client.password = "admin"
    client.token = "expired"
    client._ensure_auth = AsyncMock()

    async def _reauth():
        client.token = "fresh"
        return True

    client.authenticate = AsyncMock(side_effect=_reauth)

    connect_mock = AsyncMock(side_effect=[Dummy401("401"), ws_mock])
    with patch("gns3ctl.console.websockets.connect", connect_mock):
        t = asyncio.run(_open_transport(client, "p1", {"node_id": "n1", "name": "R1"}, transport="ws"))

    assert t is not None
    assert client.authenticate.await_count == 1
    assert connect_mock.await_count == 2
    assert "token=fresh" in connect_mock.call_args_list[1].args[0]
