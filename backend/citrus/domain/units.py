"""Terminal formatting for integer grams and SIM-wei (the web app has its own in web/src/lib/units.ts).

Integer arithmetic only: Decimal division rounds to 28 significant digits by default, and SIM-wei
amounts can have up to 78 digits. Values are truncated toward zero to the shown decimals."""

WEI_PER_SIM = 10**18


def _fixed(value: int, scale: int, decimals: int) -> str:
    sign = "-" if value < 0 else ""
    whole, rest = divmod(abs(value), scale)
    fraction = str(rest * 10**decimals // scale).rjust(decimals, "0")
    return f"{sign}{whole:,}.{fraction}"


def format_kg(grams: int) -> str:
    return f"{_fixed(grams, 1_000, 3)} kg"


def format_sim(wei: int) -> str:
    return f"{_fixed(wei, WEI_PER_SIM, 4)} SIM"
