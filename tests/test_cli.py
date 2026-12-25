"""Tests for compact plain-text vs --json CLI behavior."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

from click.testing import CliRunner

from gns3ctl.cli import cli


def _fake_client():
    c = AsyncMock()
    c.get_version.return_value = {"version": "3.1.0a2", "controller_host": "127.0.0.1"}
    c.get_projects.return_value = [
        {"name": "ClosedLab", "project_id": "p-closed", "status": "closed"},
        {"name": "Demo", "project_id": "p-demo", "status": "opened"},
    ]
    c.get_project.return_value = {"name": "Demo", "project_id": "p-demo", "status": "opened"}
    c.get_nodes.return_value = [
        {
            "name": "R1",
            "node_id": "n1",
            "node_type": "dynamips",
            "status": "started",
            "console_type": "telnet",
            "console": 5001,
            "ports": [
                {"name": "FastEthernet0/0", "short_name": "f0/0", "adapter_number": 0, "port_number": 0},
                {"name": "Serial2/0", "short_name": "s2/0", "adapter_number": 2, "port_number": 0},
            ],
        },
        {
            "name": "SW1",
            "node_id": "n2",
            "node_type": "ethernet_switch",
            "status": "stopped",
            "console_type": "none",
            "console": None,
            "ports": [
                {"name": "Ethernet0", "short_name": "e0", "adapter_number": 0, "port_number": 0},
            ],
        },
    ]
    c.get_node.return_value = c.get_nodes.return_value[0]
    c.get_node_links.return_value = [
        {
            "link_id": "l1",
            "nodes": [
                {"node_id": "n1", "adapter_number": 0, "port_number": 0},
                {"node_id": "n2", "adapter_number": 0, "port_number": 0},
            ],
        }
    ]
    c.get_links.return_value = c.get_node_links.return_value
    c.get_templates.return_value = [
        {"name": "c7200", "template_id": "t1", "template_type": "dynamips", "category": "router"},
        {"name": "VPCS", "template_id": "t2", "template_type": "vpcs", "category": "guest"},
    ]
    c.get_node_file.return_value = "hostname R1\n"
    c.write_node_file.return_value = None
    return c


def test_project_list_open_text_and_json():
    runner = CliRunner()
    fake = _fake_client()
    with patch("gns3ctl.commands.project.make_client", return_value=fake):
        res = runner.invoke(cli, ["project", "list", "--open"])
        assert res.exit_code == 0
        assert "Demo" in res.output
        assert "ClosedLab" not in res.output
        assert "p-demo" not in res.output  # No UUID in compact text mode

        res_json = runner.invoke(cli, ["project", "list", "--open", "--brief", "--json"])
        assert res_json.exit_code == 0
        data = json.loads(res_json.output)
        assert data == [{"name": "Demo", "project_id": "p-demo", "status": "opened"}]


def test_status_with_links_compact():
    runner = CliRunner()
    fake = _fake_client()
    with patch("gns3ctl.cli.make_client", return_value=fake):
        res = runner.invoke(cli, ["status", "-p", "Demo", "-l"])
    assert res.exit_code == 0
    assert "Project: Demo (opened, 1/2 started)" in res.output
    assert "R1" in res.output and "telnet:5001" in res.output
    assert "R1:f0/0 <-> SW1:e0" in res.output


def test_node_list_filters_and_ports_free():
    runner = CliRunner()
    fake = _fake_client()
    with patch("gns3ctl.commands.node.make_client", return_value=fake):
        res = runner.invoke(cli, ["node", "list", "-p", "Demo", "--started"])
        assert res.exit_code == 0
        assert "R1" in res.output and "SW1" not in res.output

        res_names = runner.invoke(cli, ["node", "list", "-p", "Demo", "--names"])
        assert res_names.exit_code == 0
        assert res_names.output.strip().splitlines() == ["R1", "SW1"]

        res_free = runner.invoke(cli, ["node", "ports", "-p", "Demo", "R1", "--free"])
        assert res_free.exit_code == 0
        assert "s2/0" in res_free.output
        assert "f0/0" not in res_free.output


def test_template_filter_and_file_raw_default():
    runner = CliRunner()
    fake = _fake_client()
    with patch("gns3ctl.commands.resources.make_client", return_value=fake):
        res = runner.invoke(cli, ["template", "list", "--filter", "c72"])
        assert res.exit_code == 0
        assert "c7200" in res.output
        assert "VPCS" not in res.output

    with patch("gns3ctl.commands.files.make_client", return_value=fake):
        res_r = runner.invoke(cli, ["file", "read", "-p", "Demo", "R1", "configs/r1.cfg"])
        assert res_r.exit_code == 0
        assert res_r.output == "hostname R1\n"

        res_w = runner.invoke(cli, ["file", "write", "-p", "Demo", "R1", "configs/r1.cfg", "hostname R1"])
        assert res_w.exit_code == 0
        assert "Wrote R1:configs/r1.cfg" in res_w.output


def test_send_nonzero_exit_on_failure():
    runner = CliRunner()
    fake = _fake_client()
    with (
        patch("gns3ctl.commands.console.make_client", return_value=fake),
        patch("gns3ctl.commands.console.send_commands", side_effect=RuntimeError("boom")),
    ):
        res = runner.invoke(cli, ["send", "-p", "Demo", "R1", "show version"])
    assert res.exit_code == 1
    assert "boom" in res.output


def test_config_quiet_mode():
    runner = CliRunner()
    fake = _fake_client()
    with (
        patch("gns3ctl.commands.console.make_client", return_value=fake),
        patch("gns3ctl.commands.console.send_commands", return_value="R1(config)#\nR1#"),
    ):
        res = runner.invoke(cli, ["config", "-p", "Demo", "R1", "--cmd", "int lo0", "--save", "-q"])
    assert res.exit_code == 0
    assert res.output.strip() == "R1: ok (saved)"


def test_link_connect_and_disconnect_shorthand():
    runner = CliRunner()
    fake = _fake_client()
    fake.get_node.side_effect = [
        {
            "name": "R1",
            "node_id": "n1",
            "ports": [{"name": "FastEthernet0/0", "short_name": "f0/0", "adapter_number": 0, "port_number": 0}],
        },
        {
            "name": "SW1",
            "node_id": "n2",
            "ports": [{"name": "Ethernet0", "short_name": "e0", "adapter_number": 0, "port_number": 0}],
        },
        {
            "name": "R1",
            "node_id": "n1",
            "ports": [{"name": "FastEthernet0/0", "short_name": "f0/0", "adapter_number": 0, "port_number": 0}],
        },
    ]
    fake.create_link.return_value = {"link_id": "l1"}
    fake.delete_link.return_value = None

    with patch("gns3ctl.commands.link.make_client", return_value=fake):
        res_c = runner.invoke(cli, ["link", "connect", "-p", "Demo", "R1:f0/0", "SW1:e0"])
        assert res_c.exit_code == 0
        assert "Connected R1:f0/0 <-> SW1:e0" in res_c.output

        res_d = runner.invoke(cli, ["link", "disconnect", "-p", "Demo", "R1:f0/0"])
        assert res_d.exit_code == 0
        assert "Disconnected R1:f0/0" in res_d.output


def test_node_create_short_flags():
    runner = CliRunner()
    fake = _fake_client()
    fake.create_node_from_template.return_value = {
        "name": "R1",
        "node_id": "n1",
        "node_type": "dynamips",
    }
    with patch("gns3ctl.commands.node.make_client", return_value=fake):
        res = runner.invoke(cli, ["node", "create", "-p", "Demo", "-t", "c7200", "-n", "R1"])
    assert res.exit_code == 0
    assert "Created R1 (dynamips)" in res.output


def test_global_project_flag_and_doctor():
    runner = CliRunner()
    fake = _fake_client()
    with patch("gns3ctl.cli.make_client", return_value=fake):
        res = runner.invoke(cli, ["-p", "Demo", "status"])
        assert res.exit_code == 0
        assert "Project: Demo (opened, 1/2 started)" in res.output

        doc = runner.invoke(cli, ["doctor"])
        assert doc.exit_code == 0
        assert "Server: http://localhost:3080 (OK, GNS3 3.1.0a2)" in doc.output
        assert "Open projects: Demo" in doc.output
        assert ".gns3.json" not in doc.output


def test_help_menus_clean_and_streamlined():
    runner = CliRunner()
    top = runner.invoke(cli, ["--help"])
    assert top.exit_code == 0
    assert "\n  auth " not in top.output
    assert "\n  logout " not in top.output
    assert "\n  sync " not in top.output
    assert "\n  login " in top.output
    assert "-p, --project" in top.output

    proj_help = runner.invoke(cli, ["project", "--help"])
    assert proj_help.exit_code == 0
    assert "\n  use " not in proj_help.output

    node_help = runner.invoke(cli, ["node", "--help"])
    assert node_help.exit_code == 0
    assert "start-all" not in node_help.output
    assert "stop-all" not in node_help.output
    assert "reload-all" not in node_help.output

    link_help = runner.invoke(cli, ["link", "--help"])
    assert link_help.exit_code == 0
    assert "link connect R1:f0/0 SW1:e0" in link_help.output
    assert "link disconnect R1:f0/0" in link_help.output

    console_help = runner.invoke(cli, ["console", "--help"])
    assert console_help.exit_code == 0
    assert "\n  send " not in console_help.output
    assert "reset-all" not in console_help.output
