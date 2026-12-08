"""NSE trading holidays (BSE follows the same list for equity and F&O).

Source: NSE circular NSE/FAOP/71777 (12 Dec 2025), "Trading holidays for the calendar year 2026".
Add next year's dates when NSE publishes its circular (usually in mid-December). Until then the app
treats every weekday of that year as a trading day and prints a warning on start-up.
Extra dates can also be given without a code change: HOLIDAYS=2027-01-26,2027-03-22 (env var).
"""
import os
from datetime import date, timedelta

HOLIDAYS = {
    # 2026
    date(2026, 1, 26),   # Republic Day
    date(2026, 3, 3),    # Holi
    date(2026, 3, 26),   # Shri Ram Navami
    date(2026, 3, 31),   # Shri Mahavir Jayanti
    date(2026, 4, 3),    # Good Friday
    date(2026, 4, 14),   # Dr. Baba Saheb Ambedkar Jayanti
    date(2026, 5, 1),    # Maharashtra Day
    date(2026, 5, 28),   # Bakri Id
    date(2026, 6, 26),   # Muharram
    date(2026, 9, 14),   # Ganesh Chaturthi
    date(2026, 10, 2),   # Mahatma Gandhi Jayanti
    date(2026, 10, 20),  # Dussehra
    date(2026, 11, 10),  # Diwali-Balipratipada
    date(2026, 11, 24),  # Prakash Gurpurb Sri Guru Nanak Dev
    date(2026, 12, 25),  # Christmas
}

for _d in filter(None, (s.strip() for s in os.environ.get("HOLIDAYS", "").split(","))):
    try:
        HOLIDAYS.add(date.fromisoformat(_d))
    except ValueError:
        print(f"HOLIDAYS: ignoring {_d!r} (use YYYY-MM-DD)")

KNOWN_YEARS = {d.year for d in HOLIDAYS}


def is_trading_day(d):
    return d.weekday() < 5 and d not in HOLIDAYS


def is_holiday(d):
    return d.weekday() < 5 and d in HOLIDAYS


def prev_trading_day(d):
    """d itself if it's a trading day, else the trading day before it (NSE moves expiries earlier)."""
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


if date.today().year not in KNOWN_YEARS:
    print(f"market_calendar: no NSE holidays listed for {date.today().year}; add them to market_calendar.py")
