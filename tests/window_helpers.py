from datetime import date, timedelta


def window(rows, start="2026-12-10", days=3):
    """Give each synthetic row a recorded business date."""
    first = date.fromisoformat(start)
    return [
        {**row, "entry_date": (first + timedelta(days=day)).isoformat()}
        for day in range(days)
        for row in rows
    ]
