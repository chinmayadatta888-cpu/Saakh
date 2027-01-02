"""The IPv4 addresses of this computer, and which one a phone on the same network should use."""

import ctypes
import ipaddress
import re
import socket
import sys
from dataclasses import dataclass

_VIRTUAL_TYPES = {23, 24, 53, 131}  # PPP, loopback, "virtual" adapters such as WireGuard, tunnels.
_VIRTUAL_NAMES = re.compile(
    r"virtual|vethernet|hyper-?v|vmware|vmnet|wsl|docker|vpn|\btap\b|\btun\b|wintun|tunnel|wireguard|nordlynx|tailscale|"
    r"zerotier|hamachi|anyconnect|fortinet|forticlient|globalprotect|pangp|loopback", re.I)


@dataclass(frozen=True)
class Adapter:
    address: str
    name: str
    description: str = ""
    up: bool = True
    gateway: bool = False  # It has a default route.
    metric: int = 0  # Windows prefers the lowest.
    kind: int = 6

    @property
    def virtual(self):
        return self.kind in _VIRTUAL_TYPES or bool(_VIRTUAL_NAMES.search(f"{self.name} {self.description}"))

    @property
    def usable(self):
        address = ipaddress.IPv4Address(self.address)
        return self.up and not self.virtual and address.is_private and not (address.is_loopback or address.is_link_local)


def best(found):
    """The adapter with the default route, or else any other real one that is connected. None without one."""
    return min((a for a in found if a.usable), key=lambda a: (not a.gateway, a.metric), default=None)


def adapters():
    """Every IPv4 address of this computer with its adapter. Read afresh, as the Wi-Fi may change while the server runs."""
    return _windows() if sys.platform == "win32" else _elsewhere()


def _elsewhere():
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))  # Sends nothing. It only asks which address would be used.
            found.append(Adapter(sock.getsockname()[0], "default route", gateway=True))
    except OSError:
        pass
    try:
        found += [Adapter(address, "this computer") for address in socket.gethostbyname_ex(socket.gethostname())[2]
                  if address not in {a.address for a in found}]
    except OSError:
        pass
    return found


class _SocketAddress(ctypes.Structure):
    _fields_ = [("data", ctypes.c_void_p), ("length", ctypes.c_int)]


class _Linked(ctypes.Structure):  # The start of both IP_ADAPTER_UNICAST_ADDRESS and IP_ADAPTER_GATEWAY_ADDRESS.
    _fields_ = [("length", ctypes.c_uint32), ("flags", ctypes.c_uint32), ("next", ctypes.c_void_p), ("address", _SocketAddress)]


class _AdapterAddresses(ctypes.Structure):  # The start of IP_ADAPTER_ADDRESSES, in iptypes.h.
    _fields_ = [("length", ctypes.c_uint32), ("index", ctypes.c_uint32), ("next", ctypes.c_void_p), ("id", ctypes.c_void_p),
                ("unicast", ctypes.c_void_p), ("anycast", ctypes.c_void_p), ("multicast", ctypes.c_void_p), ("dns", ctypes.c_void_p),
                ("suffix", ctypes.c_void_p), ("description", ctypes.c_wchar_p), ("name", ctypes.c_wchar_p),
                ("physical", ctypes.c_ubyte * 8), ("physical_length", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("mtu", ctypes.c_uint32), ("kind", ctypes.c_uint32), ("status", ctypes.c_int), ("index6", ctypes.c_uint32),
                ("zones", ctypes.c_uint32 * 16), ("prefix", ctypes.c_void_p), ("sent", ctypes.c_uint64), ("received", ctypes.c_uint64),
                ("wins", ctypes.c_void_p), ("gateway", ctypes.c_void_p), ("metric", ctypes.c_uint32)]


def _chain(pointer, kind):
    while pointer:
        item = kind.from_address(pointer)
        yield item
        pointer = item.next


def _ipv4(item):
    return socket.inet_ntoa(ctypes.string_at(item.address.data + 4, 4))  # sockaddr_in: family, port, then the address.


def _windows():
    size = ctypes.c_ulong(32 * 1024)
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        # AF_INET; skip anycast, multicast and DNS servers; include gateways.
        code = ctypes.windll.iphlpapi.GetAdaptersAddresses(2, 0x02 | 0x04 | 0x08 | 0x80, None, buffer, ctypes.byref(size))
        if code != 111:  # ERROR_BUFFER_OVERFLOW: size now holds what is needed.
            break
    if code:
        return []
    return [Adapter(_ipv4(address), a.name or "", a.description or "", a.status == 1, bool(a.gateway), a.metric, a.kind)
            for a in _chain(ctypes.addressof(buffer), _AdapterAddresses) for address in _chain(a.unicast, _Linked)]
