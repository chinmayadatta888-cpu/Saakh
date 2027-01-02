"""Find out why a phone cannot open a card. Changes nothing, scans nothing, and talks only to this computer.

Run while the server is running: .\\venv\\Scripts\\python.exe -m scripts.network_check [--port 8000]
"""

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

from app import card_urls, config, network  # noqa: F401  config loads the settings as the server does.

START = r".\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port {port}"
RULE = ('New-NetFirewallRule -DisplayName "Saakh {port}" -Direction Inbound -Protocol TCP -LocalPort {port} '
        '-Action Allow -Profile Private -RemoteAddress LocalSubnet')
# Devices that Windows already tried to reach. Nothing is sent to them here.
NEIGHBOURS = (
    "$i=(Get-NetIPAddress -IPAddress '{address}').InterfaceIndex;"
    "$g=@((Get-NetRoute -InterfaceIndex $i -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue).NextHop);"
    "$n=@(Get-NetNeighbor -InterfaceIndex $i -AddressFamily IPv4 | Where-Object {{ $_.IPAddress -notin $g -and $_.State -ne 'Permanent' "
    "-and $_.LinkLayerAddress -ne 'FF-FF-FF-FF-FF-FF' }});"
    "@{{category=\"$((Get-NetConnectionProfile -InterfaceIndex $i).NetworkCategory)\";"
    "silent=@($n | Where-Object {{ $_.State -in 'Unreachable','Incomplete' }}).Count;"
    "answered=@($n | Where-Object {{ $_.State -in 'Reachable','Stale','Delay','Probe' }}).Count}} | ConvertTo-Json -Compress")


def run(command):
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def bound_hosts(port, table):
    """The addresses that something listens on, from the output of netstat -ano (its words depend on the Windows language)."""
    hosts = set()
    for line in table.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0] == "TCP" and parts[1].endswith(f":{port}") and parts[2].endswith(":0"):
            hosts.add(parts[1].rpartition(":")[0].strip("[]"))
    return sorted(hosts)


def answers(url):
    """(whether Saakh answers there, a short reason). Never through a proxy."""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"{url}/health", timeout=4) as response:
            ok = json.load(response).get("ok") is True
            return ok, f"HTTP {response.status}" if ok else "something else answers on this port"
    except urllib.error.HTTPError as error:
        return False, f"HTTP {error.code}; something else may be using this port"
    except (OSError, ValueError, AttributeError) as error:
        return False, type(getattr(error, "reason", error)).__name__


def network_facts(address):
    try:
        return json.loads(run(["powershell", "-NoProfile", "-NonInteractive", "-Command", NEIGHBOURS.format(address=address)]))
    except ValueError:
        return {}


def report(port):
    """Print what was found. True if a phone on the same network should be able to open a card, as far as this computer can tell."""
    hosts = bound_hosts(port, run(["netstat", "-ano"]))
    print(f"1. Server on port {port}")
    print("   Bound to: " + (", ".join(hosts) if hosts else "nothing. The server is not running."))
    everywhere = "0.0.0.0" in hosts
    if not everywhere:
        print("   WARNING: not bound to 0.0.0.0, so a phone cannot reach it. Start it with:\n   " + START.format(port=port))

    found = network.adapters()
    chosen = network.best(found)
    print("\n2. IPv4 addresses of this computer")
    for a in sorted(found, key=lambda a: a != chosen):
        why = ("USED FOR THE QR" if a == chosen else "skipped: virtual or VPN" if a.virtual else "skipped: not connected" if not a.up
               else "not used" if a.usable else "skipped: not a private network address")
        print(f"   {a.address:<16} {a.name:<30} {'default route' if a.gateway else '':<14} {why}")
    if chosen is None:
        print("   WARNING: no usable address. Connect to a network, or set PUBLIC_BASE_URL.")

    base, _ = card_urls.address(port)
    configured = bool(os.environ.get("PUBLIC_BASE_URL", "").strip())
    print(f"\n3. The QR encodes\n   {base}/c/<the card's private code>")
    print("   From PUBLIC_BASE_URL." if configured else "   From the adapter above; PUBLIC_BASE_URL is not set.")

    print("\n4. Does the server answer this computer through that address?")
    target = f"http://{chosen.address}:{port}" if chosen else f"http://127.0.0.1:{port}"
    ok, reason = answers(target)
    print(f"   {'YES' if ok else 'NO '}  {target}/health  ({reason})")
    print("   This does not pass through the firewall or the Wi-Fi, so a phone can still be blocked.")

    facts = network_facts(chosen.address) if chosen else {}
    print("\n5. Firewall command for a PRIVATE network (PowerShell as administrator, once)\n   " + RULE.format(port=port))
    if facts.get("category"):
        print(f"   Windows treats this network as {facts['category']}." + (
            "" if facts["category"] == "Private" else " The command has no effect until you mark it as Private, "
            "which you should do only for your own hotspot or home Wi-Fi."))

    blocked = facts.get("silent", 0) >= 3 and not facts.get("answered")
    print("\n6. Do devices on this network reach each other?")
    if blocked:
        print(f"   PROBABLY NOT. Windows tried to reach {facts['silent']} other devices and none answered. College, office and guest\n"
              "   Wi-Fi often block this on purpose. No setting on this computer changes it. Connect this computer to your\n"
              "   phone's hotspot, restart the server and open a new card.")
    else:
        print(f"   Not known. {facts.get('answered', 0)} other devices answered Windows recently.")

    ready = ok and everywhere and not blocked
    print(f"\nTest: type {base}/health on the phone, with http:// in front. It should show {{\"ok\":true}}.")
    print("If it opens, the server window shows a line with the address of the phone.")
    return ready


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8000)
    sys.exit(0 if report(parser.parse_args().port) else 1)


if __name__ == "__main__":
    main()
