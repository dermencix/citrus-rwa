"""Terminal formatting for integer grams and SIM-wei (the web app has its own in web/src/lib/units.ts)."""

from decimal import Decimal

WEI_PER_SIM = 10**18


def format_kg(grams: int) -> str:
    kg = Decimal(grams) / 1000
    return f"{kg:,.3f} kg"


def format_sim(wei: int) -> str:
    sim = Decimal(wei) / WEI_PER_SIM
    return f"{sim:,.4f} SIM"
