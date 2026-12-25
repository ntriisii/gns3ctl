"""Tests for configuration precedence, URL parsing, and hardened auth cache."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from gns3ctl import auth, config
from gns3ctl.exceptions import GNS3Error


def test_parse_server_url_variants():
    assert config.parse_server_url("http://10.0.0.5:3081") == ("10.0.0.5", 3081, False)
    assert config.parse_server_url("https://gns3.example.com") == ("gns3.example.com", 443, True)
    assert config.parse_server_url("http://gns3.example.com") == ("gns3.example.com", 80, False)
    assert config.parse_server_url("192.168.1.10:3080") == ("192.168.1.10", 3080, False)
    assert config.parse_server_url("lab.local") == ("lab.local", 3080, False)
    with pytest.raises(GNS3Error):
        config.parse_server_url("ftp://host:21")


def test_resolve_settings_precedence(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for k in [
        "GNS3_URL",
        "GNS3_HOST",
        "GNS3_PORT",
        "GNS3_USERNAME",
        "GNS3_PASSWORD",
        "GNS3_USE_HTTPS",
        "GNS3_VERIFY_SSL",
        "GNS3_TIMEOUT",
        "GNS3_PROJECT",
    ]:
        monkeypatch.delenv(k, raising=False)

    # Zero-config defaults
    s = config.resolve_settings()
    assert s.base_url == "http://localhost:3080"
    assert s.username == "admin"
    assert s.password == "admin"
    assert s.password_explicit is False

    # Config file overrides defaults
    cfg_file = config.save_user_config(
        {"url": "https://cfg.local:9443", "username": "alice", "verify_ssl": False, "timeout": 12}
    )
    assert cfg_file.is_file()
    assert stat.S_IMODE(cfg_file.stat().st_mode) == 0o600
    s = config.resolve_settings()
    assert s.base_url == "https://cfg.local:9443"
    assert s.username == "alice"
    assert s.password is None
    assert s.verify_ssl is False
    assert s.timeout == 12.0

    # Env overrides config file
    monkeypatch.setenv("GNS3_URL", "http://env.local:4000")
    monkeypatch.setenv("GNS3_PASSWORD", "envpass")
    s = config.resolve_settings()
    assert s.base_url == "http://env.local:4000"
    assert s.password == "envpass"
    assert s.password_explicit is True

    # CLI overrides env (including explicit --password admin)
    s = config.resolve_settings(host="cli.local", port=5000, password="admin")
    assert s.base_url == "http://cli.local:5000"
    assert s.password == "admin"
    assert s.password_explicit is True


def test_auth_cache_permissions_and_no_password(tmp_path):
    target = tmp_path / "gns3ctl" / "auth.json"
    auth.save_auth("http://localhost:3080", "tok123", "admin", path=target)
    assert target.is_file()
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data == {"base_url": "http://localhost:3080", "token": "tok123", "username": "admin"}
    assert "password" not in data

    # With explicit password
    auth.save_auth("http://localhost:3080", "tok456", "bob", password="secret", path=target)
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["password"] == "secret"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600

    assert auth.clear_auth(path=target) is True
    assert auth.clear_auth(path=target) is False


def test_default_config_file_matches_defaults():
    repo_cfg_path = Path(__file__).resolve().parent.parent / "config.json"
    data = json.loads(repo_cfg_path.read_text(encoding="utf-8"))
    assert data == {
        "host": config.DEFAULT_HOST,
        "port": config.DEFAULT_PORT,
        "username": config.DEFAULT_USERNAME,
        "password": config.DEFAULT_PASSWORD,
        "use_https": False,
        "verify_ssl": True,
        "timeout": config.DEFAULT_TIMEOUT,
        "project": None,
    }
