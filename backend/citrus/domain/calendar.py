from datetime import date, timedelta


def day_to_date(start: date, day: int) -> date:
    """SimClock day index -> calendar date (day 0 is the scenario start)."""
    return start + timedelta(days=day)


def date_to_day(start: date, value: date) -> int:
    return (value - start).days
