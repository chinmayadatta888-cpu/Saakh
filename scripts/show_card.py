"""Seed an explicitly synthetic card and print its local and LAN URLs."""

import argparse
import ipaddress
import socket
from datetime import datetime, timedelta

from app import store

SLUG = "synthetic-card-demo"
NAME = "Synthetic demo data · DEMO ONLY"
SOURCE = "synthetic_card_demo"
DAYS = 21


def seed_demo():
    store.init_db()
    founder = store.get_founder_by_slug(SLUG)
    if founder is None:
        founder_id = store.get_or_create_founder(SLUG, NAME, is_demo=True)
        founder = store.get_founder(founder_id)
    if not founder or not founder["is_demo"] or founder["display_name"] != NAME:
        raise RuntimeError("The reserved demo slug belongs to another profile.")
    founder_id = founder["id"]
    entries = store.list_entries(founder_id)
    if any(row["source"] != SOURCE for row in entries):
        raise RuntimeError("The demo profile contains non-seed entries; no changes made.")
    existing_days = {row["entry_date"] for row in entries}
    end = max((datetime.strptime(day, "%Y-%m-%d").date() for day in existing_days),
              default=datetime.now(store.INDIA_TIME).date())
    for offset in reversed(range(DAYS)):
        day = (end - timedelta(days=offset)).isoformat()
        if day in existing_days:
            continue
        facts = {"sold": [{"item": "Synthetic demo meals", "quantity": 20 + offset % 7,
                           "unit_price": 60}],
                 "spent": [{"item": "Synthetic demo milk", "quantity": 1, "unit": "batch", "amount": 200}]}
        turn_id = store.save_turn(founder_id, "demo", "Synthetic demo data · DEMO ONLY", "text", facts)
        store.save_entries(founder_id, turn_id, facts, day, source=SOURCE)
    store.set_card_sharing(founder_id, True)
    return SLUG


def lan_address():
    # UDP connect selects a local route without sending application data.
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
        address = ipaddress.IPv4Address(candidate)
        if address.is_private and not (address.is_loopback or address.is_link_local):
            return str(address)
    raise RuntimeError("No private LAN IPv4 address found. Use --lan-ip with your laptop's LAN address.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lan-ip", help="Override the detected private LAN IPv4 address")
    args = parser.parse_args()
    try:
        address = ipaddress.IPv4Address(args.lan_ip or lan_address())
        if not address.is_private or address.is_loopback or address.is_link_local:
            raise ValueError("Use a private, non-loopback LAN IPv4 address.")
        slug = seed_demo()
    except (ValueError, RuntimeError, OSError) as exc:
        parser.error(str(exc))
    for base in ("http://localhost:8000", f"http://{address}:8000"):
        print(f"{base}/card/{slug}")
        print(f"{base}/api/card/{slug}/qr")


if __name__ == "__main__":
    main()
