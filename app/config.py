from __future__ import annotations

import os
import socket
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "give_thanks.db"


def get_host_pin() -> str:
    return os.getenv("HOST_PIN", "1234").strip() or "1234"


def get_db_path() -> Path:
    raw = os.getenv("DB_PATH", "").strip()
    path = Path(raw) if raw else DEFAULT_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def get_port() -> int:
    try:
        return int(os.getenv("PORT", "8000"))
    except ValueError:
        return 8000


def get_lan_ip() -> str | None:
    """Best-effort detection of the machine's LAN IP for home Wi-Fi QR codes."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        return None
    finally:
        sock.close()
    return None


def resolve_public_base_url(request_base_url: str) -> str:
    """Resolve the best base URL for share links & QR codes.

    Uses PUBLIC_BASE_URL if explicitly configured. Otherwise, if the incoming
    request used localhost/127.0.0.1, swaps in the machine's LAN IP so phones
    on the same Wi-Fi network can scan the QR code and connect directly.
    """
    configured = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if configured:
        return configured

    base = request_base_url.rstrip("/")
    for local_host in ("http://localhost", "http://127.0.0.1", "http://0.0.0.0"):
        if base.startswith(local_host):
            lan_ip = get_lan_ip()
            if lan_ip:
                return base.replace(local_host, f"http://{lan_ip}", 1)
    return base
