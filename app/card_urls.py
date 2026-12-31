"""Canonical, phone-accessible URLs for shared Saakh Cards."""

import ipaddress
import os
import socket
from urllib.parse import quote, urlsplit, urlunsplit


def lan_address():
    candidates = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            candidates.append(sock.getsockname()[0])
    except OSError:
        pass
    try:
        candidates.extend(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    for candidate in candidates:
        try:
            address = ipaddress.IPv4Address(candidate)
        except ipaddress.AddressValueError:
            continue
        if address.is_private and not (address.is_loopback or address.is_link_local):
            return str(address)
    raise RuntimeError("No private LAN IPv4 address found. Set PUBLIC_BASE_URL.")


def public_base(port=8000, *, lan_ip=None):
    configured = os.environ.get("PUBLIC_BASE_URL", "").strip()
    if configured:
        try:
            parts = urlsplit(configured)
            valid = (parts.scheme in {"http", "https"} and parts.hostname and
                     parts.username is None and parts.password is None and
                     not parts.query and not parts.fragment)
            _ = parts.port
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("PUBLIC_BASE_URL must be a valid HTTP(S) base URL without credentials, query or fragment.")
        return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))
    address = ipaddress.IPv4Address(lan_ip or lan_address())
    if not address.is_private or address.is_loopback or address.is_link_local:
        raise ValueError("Use a private, non-loopback LAN IPv4 address.")
    if not 1 <= int(port) <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    return f"http://{address}:{port}"


def card_links(slug, port=8000, *, lan_ip=None):
    base = public_base(port, lan_ip=lan_ip)
    encoded = quote(slug, safe="")
    return {"card_url": f"{base}/card/{encoded}", "qr_url": f"{base}/api/card/{encoded}/qr"}
