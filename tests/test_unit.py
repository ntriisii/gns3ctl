from gns3ctl.cli import _parse_kv
from gns3ctl.console import parse_command_list
from gns3ctl.context import resolve_interface


def test_parse_kv_types():
    res = _parse_kv(("ram=512", "locked=true", "idlepc=0x60123", "ratio=1.5"))
    assert res == {"ram": 512, "locked": True, "idlepc": "0x60123", "ratio": 1.5}


def test_parse_command_list_comments_and_semicolons():
    cmds = parse_command_list("int fa0/0;ip add 1.1.1.1 255.255.255.0\n! comment\nno shut")
    assert cmds == ["int fa0/0", "ip add 1.1.1.1 255.255.255.0", "no shut"]


def test_resolve_interface_by_ports_and_fallback():
    node = {
        "name": "SW1",
        "ports": [
            {"name": "Ethernet0/0", "short_name": "e0/0", "adapter_number": 0, "port_number": 0},
            {"name": "Ethernet1/2", "short_name": "e1/2", "adapter_number": 1, "port_number": 2},
        ],
    }
    assert resolve_interface(node, "Ethernet1/2") == (1, 2)
    assert resolve_interface(node, "e0/0") == (0, 0)
    assert resolve_interface(node, "fa2/1") == (2, 1)
