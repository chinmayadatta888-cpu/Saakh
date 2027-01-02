"""The synthetic shop histories: 21 made-up days each, for the golden suite and for "Load sample business".

Nothing here comes from a real shop. Every row is saved with the source "seed_demo", and every card made
from it says "Sample data".
"""

from datetime import timedelta
import random

from app import context, memory, store

SOURCE = store.SAMPLE_SOURCE
DAYS = 21
DEFAULT_SEED = 20261221
SEED_OFFSET = {"A": 0, "B": 10_009}
SHOP_FOR = {"ta-IN": "A", "en-IN": "A", "te-IN": "B"}
SHOP = {"A": ("Tiffin kitchen (synthetic sample)", "Coimbatore"), "B": ("Tea stall (synthetic sample)", "Guntur")}
SEED_DATA = {
    "A": {
        "slug": "seed-founder-a",
        "display_name": "Founder A - Synthetic Tiffin Kitchen",
        "products": ["Idli plate", "Dosa plate", "Lemon rice", "Special chutney", "Rice", "Oil", "Gas"],
        "suppliers": ["Anand Rice Traders", "Tamil Nadu Oil Depot", "Cauvery Wholesale", "Nallur Gas Depot"],
        "customers": ["Kavya Hostel Canteen", "Mullai Office Tiffin", "Anbu Events"],
        "sales": [("Idli plate", 24, 45), ("Dosa plate", 17, 55), ("Lemon rice", 12, 60)],
        "extra_sale": ("Special chutney", 10, 8),
        "cost_item": "Rice",
        "cost_supplier": "Anand Rice Traders",
        "cost_unit": "kg",
        "weekly_qty": 25,
        "weekly_costs": [48, 54, 60],
        "secondary_item": "Oil",
        "secondary_supplier": "Tamil Nadu Oil Depot",
        "secondary_unit": "litre",
        "secondary_qty": 8,
        "secondary_costs": [138, 143, 151],
        "debt_person": "Kavya Hostel Canteen",
        "debt_amounts": [450, 800, 1200],
        "paid_amount": 300,
        "dip_week": 2,
        "dip_factor": 0.76,
        "bills": [
            ("A-INV-01", "Anand Rice Traders", "Rice", 25, "kg", 1200, "2026-12-01", "2026-12-08", 7),
            ("A-INV-02", "Anand Rice Traders", "Rice", 25, "kg", 1350, "2026-12-08", "2026-12-15", 7),
            ("A-INV-03", "Tamil Nadu Oil Depot", "Oil", 8, "litre", 1208, "2026-12-15", "2026-12-22", 7),
        ],
    },
    "B": {
        "slug": "seed-founder-b",
        "display_name": "Founder B - Synthetic Andhra Tea Stall",
        "products": ["Masala tea cup", "Samosa", "Biscuit packet", "Tea powder", "Milk", "Sugar", "Cooking oil"],
        "suppliers": ["Ravi Tea Supply", "Srinivas Snack Wholesale", "Guntur Dairy"],
        "customers": ["Andhra Lodge Canteen", "Vijaya Office", "Sita Events"],
        "sales": [("Masala tea cup", 62, 15), ("Samosa", 26, 20), ("Biscuit packet", 22, 10)],
        "extra_sale": None,
        "cost_item": "Tea powder",
        "cost_supplier": "Ravi Tea Supply",
        "cost_unit": "kg",
        "weekly_qty": 5,
        "weekly_costs": [360, 395, 430],
        "secondary_item": "Milk",
        "secondary_supplier": "Guntur Dairy",
        "secondary_unit": "litre",
        "secondary_qty": 40,
        "secondary_costs": [50, 53, 57],
        "debt_person": "Andhra Lodge Canteen",
        "debt_amounts": [900, 1000, 1250],
        "paid_amount": 600,
        "dip_week": 1,
        "dip_factor": 0.82,
        "bills": [
            ("B-INV-01", "Ravi Tea Supply", "Tea powder", 5, "kg", 1800, "2026-12-01", "2026-12-08", 7),
            ("B-INV-02", "Ravi Tea Supply", "Tea powder", 5, "kg", 1975, "2026-12-08", "2026-12-15", 7),
            ("B-INV-03", "Guntur Dairy", "Milk", 40, "litre", 2280, "2026-12-15", "2026-12-22", 7),
        ],
    },
}


def day_facts(data, rng, day_index):
    """What the shop recorded on one of its 21 days."""
    week = day_index // 7
    dip = data["dip_factor"] if week == data["dip_week"] else 1.0
    facts = {"sold": [], "spent": [], "owed_to_me": [], "dues_paid": []}
    for item, base_qty, price in data["sales"]:
        quantity = max(1, round((base_qty + rng.randint(-3, 3)) * dip))
        facts["sold"].append({"item": item, "quantity": quantity, "unit_price": price})
    if data["extra_sale"] and day_index in (5, 12, 19):
        item, quantity, price = data["extra_sale"]
        facts["sold"].append({"item": item, "quantity": quantity + week, "unit_price": price})
    if day_index in (0, 7, 14):
        for kind in ("cost", "secondary"):
            quantity = data["weekly_qty" if kind == "cost" else "secondary_qty"]
            unit_cost = data["weekly_costs" if kind == "cost" else "secondary_costs"][week]
            facts["spent"].append({"item": data[f"{kind}_item"], "quantity": quantity,
                                   "unit": data[f"{kind}_unit"], "amount": quantity * unit_cost})
    if day_index in (1, 8, 15):
        facts["owed_to_me"].append({"person": data["debt_person"], "amount": data["debt_amounts"][week]})
    if day_index == 10:
        facts["dues_paid"].append({"person": data["debt_person"], "amount": data["paid_amount"]})
    return facts


def load(founder_id, language, *, today=None):
    """Fill an empty persona with a synthetic shop, up to today. False if it already holds records.

    The 21 days are repeated backwards until they cover the whole of last month, so that the month cards
    have something to show. Debts come from the newest 21 days only, or they would add up.
    """
    today = today or context.today()
    code = SHOP_FOR[language]
    data = SEED_DATA[code]
    first_needed = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    repeats = -(-((today - first_needed).days + 1) // DAYS)
    history = []
    for repeat in reversed(range(repeats)):
        rng = random.Random(DEFAULT_SEED + SEED_OFFSET[code])
        for day_index in range(DAYS):
            facts = day_facts(data, rng, day_index)
            if repeat:
                facts["owed_to_me"], facts["dues_paid"] = [], []
            day = today - timedelta(days=repeat * DAYS + DAYS - 1 - day_index)
            if day >= first_needed:
                history.append((day.isoformat(), facts))
    if not store.save_sample_history(founder_id, history):
        return False
    shop, area = SHOP[code]
    memory.remember(founder_id, [{"kind": "business_type", "text": shop, "confidence": "clear"},
                                 {"kind": "location", "text": area, "confidence": "clear"}])
    return True
