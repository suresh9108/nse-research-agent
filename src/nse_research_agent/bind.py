"""Private bind policy for the host API.

The engine stays on localhost or a private LAN address. Public binds are refused.
"""

from __future__ import annotations

import ipaddress


class BindError(RuntimeError):
    pass


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    text = host.strip().lower()
    if text in LOOPBACK_HOSTS or text == "testclient":
        return True
    try:
        return ipaddress.ip_address(text).is_loopback
    except ValueError:
        return False


def is_private_bind(host: str) -> bool:
    text = (host or "").strip()
    if text.lower() in LOOPBACK_HOSTS:
        return True
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return bool(address.is_private or address.is_loopback or address.is_link_local)


def require_private_bind(host: str) -> str:
    if is_private_bind(host):
        return host
    raise BindError(
        "The private API binds only to localhost or a private LAN address. "
        "Set NSE_AGENT_HOST to 127.0.0.1 or a private address. Public binds are refused."
    )
