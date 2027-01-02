"""Canonical, phone-accessible URLs for shared Saakh Cards."""

import ipaddress
import logging
import os
import socket
import sys
import threading
import time
from urllib.parse import quote, urlsplit, urlunsplit

from app import network

LOG = logging.getLogger(__name__)


def lan_address():
    chosen = network.best(network.adapters())
    if chosen is None:
        raise RuntimeError("No private LAN IPv4 address found. Set PUBLIC_BASE_URL.")
    return chosen.address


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


_reached = {}  # (address, port) -> (when it was tried, whether it answered)
REACH_SECONDS = 20


def reachable(address, port):
    """Whether this server answers on its network address. With --host 127.0.0.1 it does not."""
    tried = _reached.get((address, port))
    if tried and time.monotonic() - tried[0] < REACH_SECONDS:
        return tried[1]
    try:
        with socket.create_connection((address, port), timeout=0.5):
            answer = True
    except OSError:
        answer = False
    _reached[(address, port)] = (time.monotonic(), answer)
    return answer


def _only_here(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.casefold().rstrip(".") == "localhost" or host.casefold().endswith(".localhost")


def address(port=8000):
    """(base URL, local_only) for links and QR codes: PUBLIC_BASE_URL, or the best network address, or this computer.

    local_only is True when a phone cannot open the link, as when the server was started without --host 0.0.0.0.
    The pages then say so, so that a QR code that cannot work is never shown without a warning.
    """
    if os.environ.get("PUBLIC_BASE_URL", "").strip():
        try:
            base = public_base()
            return base, _only_here(urlsplit(base).hostname)
        except ValueError:
            LOG.error("PUBLIC_BASE_URL is not a valid http or https address, so it is ignored.")
    try:
        lan = lan_address()
    except RuntimeError:
        lan = None
    if lan:
        return f"http://{lan}:{port}", not reachable(lan, port)
    return f"http://localhost:{port}", True


def listening_port(request):
    """The port this request came in on, as the server sees it and not as the visitor wrote it."""
    return (request.scope.get("server") or (None, None))[1] or 8000


def server_port():
    """The port given to uvicorn on its command line, or its default."""
    args = sys.argv
    for index, arg in enumerate(args):
        value = arg.partition("=")[2] if arg.startswith("--port=") else args[index + 1] if arg == "--port" and index + 1 < len(args) else ""
        if value.isdecimal():
            return int(value)
    return int(os.environ["UVICORN_PORT"]) if os.environ.get("UVICORN_PORT", "").isdecimal() else 8000


def announce():
    """Print the address on the cards, once the server has had time to open its port."""
    def work():
        port = server_port()
        for _ in range(40):
            if reachable("127.0.0.1", port) or reachable("::1", port):
                break
            _reached.clear()
            time.sleep(0.25)
        _reached.clear()
        base, local_only = address(port)
        LOG.info("QR codes and card links encode %s/c/<the card's private code>", base)
        if local_only:
            LOG.warning("A PHONE CANNOT OPEN THEM: this server accepts only this computer. Start it with --host 0.0.0.0, "
                        "or set PUBLIC_BASE_URL to an address that reaches it.")
        else:
            LOG.info("To test the connection, type %s/health on the phone. If it does not open, run: "
                     "python -m scripts.network_check", base)
    threading.Thread(target=work, daemon=True).start()
