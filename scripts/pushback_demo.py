"""Validate and print the isolated synthetic credit-order pushback demo."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from app import decision_tools, store

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "web" / "pushback_demo.json"
LANGUAGES = ("ta-IN", "te-IN", "en-IN")


def load_fixture():
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    if fixture.get("label") != "Synthetic demo data · DEMO ONLY":
        raise ValueError("The pushback fixture must carry the synthetic demo label.")
    return fixture


def build_story(language="ta-IN"):
    """Run the scenario through deterministic tools in a temporary SQLite DB."""
    if language not in LANGUAGES:
        raise ValueError("Choose ta-IN, te-IN, or en-IN.")
    fixture = load_fixture()
    inputs = fixture["inputs"]
    line = fixture["languages"][language]
    today = date.fromisoformat(fixture["as_of"])

    with tempfile.TemporaryDirectory(prefix="saakh-pushback-demo-") as directory:
        with patch.object(store, "DB_PATH", Path(directory) / "demo.sqlite"):
            store.init_db()
            founder_id = store.get_or_create_founder(
                "synthetic-pushback", "Synthetic pushback demo", is_demo=True
            )
            store.record_cash_position(founder_id, inputs["cash"], source="synthetic_demo")
            for index, item in enumerate(inputs["existing_outflows"]):
                kind = "supplier_due" if index != 1 else "expected_cash_out"
                store.add_business_commitment(
                    founder_id, kind, item["amount"],
                    due_on=(today + timedelta(days=item["due_in_days"])).isoformat(),
                    party="Synthetic demo only", description="Existing committed outflow · DEMO ONLY",
                )
            store.add_business_commitment(
                founder_id, "expected_cash_in", inputs["expected_in"],
                due_on=(today + timedelta(days=inputs["expected_in_due_days"])).isoformat(),
                party="Synthetic demo customer", description="Expected payment · DEMO ONLY",
            )
            result = decision_tools.simulate_decision(
                founder_id,
                order_cost=inputs["proposed_order_cost"],
                customer_payment_amount=inputs["customer_payment"],
                customer_payment_days=inputs["customer_payment_days"],
                supplier_due_days=inputs["order_due_days"],
                today=today,
            )
            draft = decision_tools.draft_message(
                recipient="Synthetic demo customer", advance_amount=result["cash_gap"],
                language=language,
            )

    expected = fixture["expected"]
    if result["cash_gap"] != expected["cash_gap"]:
        raise AssertionError(f"Cash gap mismatch: {result['cash_gap']} != {expected['cash_gap']}")
    if result["projected_cash_after_customer_payment"] != expected["cash_after_customer_payment"]:
        raise AssertionError("Post-payment projection does not match the fixture.")
    if result["known_committed_out_before_payment"] != fixture["inputs"]["existing_committed_outflows"]:
        raise AssertionError("Existing committed outflows do not match the fixture.")
    if draft["message"] != line["draft"] or draft["advance_amount"] != expected["cash_gap"]:
        raise AssertionError("The localized advance request does not match the fixture.")
    return {
        "label": fixture["label"], "language": language,
        "result": result, "reply": line["reply"], "whatsapp_draft": draft["message"],
        "saved_to_project_database": False,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=LANGUAGES, default="ta-IN")
    args = parser.parse_args()
    story = build_story(args.language)
    print(story["label"])
    print(f"Language: {story['language']}")
    print(f"Cash gap: ₹{story['result']['cash_gap']:,.0f}")
    print(f"Cash after the later customer payment: ₹{story['result']['projected_cash_after_customer_payment']:,.0f}")
    print(f"Saakh: {story['reply']}")
    print(f"WhatsApp draft: {story['whatsapp_draft']}")
    print("Offline preflight passed. Data used a temporary database; nothing was saved to the project DB.")


if __name__ == "__main__":
    main()
