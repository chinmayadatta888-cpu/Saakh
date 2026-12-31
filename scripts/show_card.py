"""Seed an explicitly synthetic card and print its local and LAN URLs."""

import argparse
from datetime import datetime, timedelta

from app import card_urls, config, store  # Load normal runtime settings for the CLI.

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lan-ip", help="Override the detected private LAN IPv4 address")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        links = card_urls.card_links(SLUG, args.port, lan_ip=args.lan_ip)
        slug = seed_demo()
    except (ValueError, RuntimeError, OSError) as exc:
        parser.error(str(exc))
    print(links["card_url"])
    print(links["qr_url"])
    print(r"Start: .\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000")


if __name__ == "__main__":
    main()
