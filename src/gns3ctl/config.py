"""User configuration, environment variable parsing, and settings resolution."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from .exceptions import GNS3Error

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 3080
DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "admin"
DEFAULT_TIMEOUT = 30.0


def get_config_dir() -> Path:
    """Return the XDG-compliant configuration directory for gns3ctl."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "gns3ctl"


def get_user_config_file() -> Path:
    return get_config_dir() / "config.json"


def _parse_bool(value: Any, *, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return default


def parse_server_url(url: str) -> Tuple[str, int, bool]:
    """Parse a GNS3 server URL into (host, port, use_https).

    Supports:
      - http://host:3080
      - https://host
      - http://host
      - host:3080
      - host
    """
    raw = url.strip()
    if not raw:
        raise GNS3Error("Server URL cannot be empty.")

    explicit_scheme = "://" in raw
    parsed = urlparse(raw if explicit_scheme else f"http://{raw}")

    if parsed.scheme not in ("http", "https"):
        raise GNS3Error(
            f"Unsupported URL scheme '{parsed.scheme}' in '{url}'. Use http:// or https://."
        )
    if not parsed.hostname:
        raise GNS3Error(f"Could not determine host from URL '{url}'.")

    use_https = parsed.scheme == "https"
    if parsed.port is not None:
        port = parsed.port
    elif explicit_scheme:
        port = 443 if use_https else 80
    else:
        port = DEFAULT_PORT

    return parsed.hostname, port, use_https


def load_user_config() -> Dict[str, Any]:
    path = get_user_config_file()
    if not path.is_file():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_user_config(data: Dict[str, Any]) -> Path:
    path = get_user_config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass

    fd, tmp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


@dataclass
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    username: str = DEFAULT_USERNAME
    password: Optional[str] = DEFAULT_PASSWORD
    use_https: bool = False
    verify_ssl: bool = True
    timeout: float = DEFAULT_TIMEOUT
    project: Optional[str] = None
    password_explicit: bool = False

    @property
    def base_url(self) -> str:
        scheme = "https" if self.use_https else "http"
        host_part = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        return f"{scheme}://{host_part}:{self.port}"


def resolve_settings(
    *,
    url: Optional[str] = None,
    host: Optional[str] = None,
    port: Optional[int] = None,
    username: Optional[str] = None,
    password: Optional[str] = None,
    use_https: Optional[bool] = None,
    verify_ssl: Optional[bool] = None,
    timeout: Optional[float] = None,
    project: Optional[str] = None,
) -> Settings:
    """Resolve connection settings with strict precedence:
    CLI explicit args > environment variables > user config.json > built-in defaults.
    """
    cfg = load_user_config()

    # 4. Built-in defaults
    r_host = DEFAULT_HOST
    r_port = DEFAULT_PORT
    r_https = False
    r_verify_ssl = True
    r_timeout = DEFAULT_TIMEOUT
    r_username = DEFAULT_USERNAME
    r_password: Optional[str] = None
    r_project: Optional[str] = None
    has_user_or_auth_cfg = False
    password_explicit = False

    # 3. User config.json
    if cfg.get("url"):
        r_host, r_port, r_https = parse_server_url(str(cfg["url"]))
    if cfg.get("host") is not None:
        r_host = str(cfg["host"])
    if cfg.get("port") is not None:
        r_port = int(cfg["port"])
    if cfg.get("use_https") is not None:
        r_https = _parse_bool(cfg["use_https"], default=r_https)
    if cfg.get("verify_ssl") is not None:
        r_verify_ssl = _parse_bool(cfg["verify_ssl"], default=r_verify_ssl)
    if cfg.get("timeout") is not None:
        r_timeout = float(cfg["timeout"])
    if cfg.get("username") is not None:
        r_username = str(cfg["username"])
        has_user_or_auth_cfg = True
    if cfg.get("password") is not None:
        r_password = str(cfg["password"])
        has_user_or_auth_cfg = True
        password_explicit = True
    if cfg.get("project") is not None:
        r_project = str(cfg["project"])

    # 2. Environment variables
    env_url = os.environ.get("GNS3_URL")
    if env_url:
        r_host, r_port, r_https = parse_server_url(env_url)
    if os.environ.get("GNS3_HOST"):
        r_host = os.environ["GNS3_HOST"].strip()
    if os.environ.get("GNS3_PORT"):
        try:
            r_port = int(os.environ["GNS3_PORT"].strip())
        except ValueError as exc:
            raise GNS3Error(f"Invalid GNS3_PORT value: '{os.environ['GNS3_PORT']}'") from exc
    if "GNS3_USE_HTTPS" in os.environ and os.environ["GNS3_USE_HTTPS"].strip() != "":
        r_https = _parse_bool(os.environ["GNS3_USE_HTTPS"], default=r_https)
    if "GNS3_VERIFY_SSL" in os.environ and os.environ["GNS3_VERIFY_SSL"].strip() != "":
        r_verify_ssl = _parse_bool(os.environ["GNS3_VERIFY_SSL"], default=r_verify_ssl)
    if os.environ.get("GNS3_TIMEOUT"):
        try:
            r_timeout = float(os.environ["GNS3_TIMEOUT"].strip())
        except ValueError as exc:
            raise GNS3Error(f"Invalid GNS3_TIMEOUT value: '{os.environ['GNS3_TIMEOUT']}'") from exc
    if os.environ.get("GNS3_USERNAME"):
        r_username = os.environ["GNS3_USERNAME"]
        has_user_or_auth_cfg = True
    if "GNS3_PASSWORD" in os.environ:
        r_password = os.environ["GNS3_PASSWORD"]
        has_user_or_auth_cfg = True
        password_explicit = True
    if os.environ.get("GNS3_PROJECT"):
        r_project = os.environ["GNS3_PROJECT"].strip()

    # 1. Explicit CLI overrides (only non-None values)
    if url is not None:
        r_host, r_port, r_https = parse_server_url(url)
    if host is not None:
        r_host = host
    if port is not None:
        r_port = int(port)
    if use_https is not None:
        r_https = bool(use_https)
    if verify_ssl is not None:
        r_verify_ssl = bool(verify_ssl)
    if timeout is not None:
        r_timeout = float(timeout)
    if username is not None:
        r_username = username
        has_user_or_auth_cfg = True
    if password is not None:
        r_password = password
        has_user_or_auth_cfg = True
        password_explicit = True
    if project is not None:
        r_project = project

    # Apply default password only when no custom username/auth source was configured
    if r_password is None and not has_user_or_auth_cfg and r_username == DEFAULT_USERNAME:
        r_password = DEFAULT_PASSWORD

    return Settings(
        host=r_host,
        port=r_port,
        username=r_username,
        password=r_password,
        use_https=r_https,
        verify_ssl=r_verify_ssl,
        timeout=r_timeout,
        project=r_project,
        password_explicit=password_explicit,
    )
