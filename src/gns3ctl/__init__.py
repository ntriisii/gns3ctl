"""gns3ctl - Minimal-config, token-efficient GNS3 v3 CLI."""

from .client import GNS3Client

__version__ = "0.2.0"

__all__ = ["GNS3Client", "__version__"]
