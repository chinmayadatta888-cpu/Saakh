"""Print today's use of outside services and its estimated cost. Makes no service call."""

import argparse
import sys

from app import config, ledger, paid  # noqa: F401  (config loads DAILY_BUDGET_INR from .env)


def report(day):
    lines = [f"Outside services used on {day} (India time)", ""]
    totals = ledger.totals(day)
    for (provider, source), counts in sorted(totals.items()):
        prices = ledger.cost(provider, counts)
        lines.append(f"{provider} ({'the web server' if source == 'server' else 'live tests and scripts'})")
        for name in ledger.MEASURES:
            if counts.get(name):
                price = f"Rs {prices[name]:>9.2f}" if name in prices else ""
                lines.append(f"  {name.replace('_', ' '):<24}{counts[name]:>14,.0f}   {price}".rstrip())
    if not totals:
        lines.append("Nothing was used.")
    lines += ["", f"Estimated cost: Rs {ledger.spent(day):.2f}   (daily budget: Rs {paid.daily_budget():g})"]
    if any(counts.get("estimated_token_calls") for counts in totals.values()):
        lines.append("'estimated token calls' ended without a token count, so their tokens are a guess.")
    if not ledger.RATES["verified"]:
        lines.append("The rates are UNVERIFIED. Check config/usage_rates.json against the providers' price pages.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", default=ledger.today(), help="YYYY-MM-DD; today by default")
    print(report(parser.parse_args(argv).day))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
