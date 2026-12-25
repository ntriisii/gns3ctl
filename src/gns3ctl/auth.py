"""Authentication token cache for gns3ctl with restricted file permissions."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from .config import get_config_dir

CACHE_FILE = get_config_dir() / "auth.json"


@dataclass
class CachedAuth:
    base_url: str
    token: str
    username: str
    password: Optional[str] = None


def _get_cache_file() -> Path:
    return CACHE_FILE


def save_auth(
    base_url: str,
    token: str,
    username: str,
    password: Optional[str] = None,
    *,
    path: Optional[Path] = None,
) -> Path:
    """Persist authentication token atomically with 0o600 permissions.

    Password is omitted unless explicitly provided by the caller.
    """
    target = path or _get_cache_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o700)
    except OSError:
        pass

    payload: Dict[str, Any] = {
        "base_url": base_url,
        "token": token,
        "username": username,
    }
    if password is not None:
        payload["password"] = password

    fd, tmp_name = tempfile.mkstemp(prefix=".auth-", suffix=".tmp", dir=str(target.parent))
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.write("\n")
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target


def load_auth() -> Optional[CachedAuth]:
    """Load cached auth token from the gns3ctl config directory."""
    path = _get_cache_file()
    if not path.is_file():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and all(k in data for k in ("base_url", "token", "username")):
            return CachedAuth(
                base_url=str(data["base_url"]),
                token=str(data["token"]),
                username=str(data["username"]),
                password=str(data["password"]) if data.get("password") is not None else None,
            )
    except Exception:
        return None
    return None


def clear_auth(*, path: Optional[Path] = None) -> bool:
    """Remove cached auth file. Returns True if a file was removed."""
    target = path or _get_cache_file()
    if target.is_file():
        target.unlink()
        return True
    return False
