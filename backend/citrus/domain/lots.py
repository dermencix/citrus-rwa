from typing import Literal

LotStatus = Literal["Active", "Expired", "Closed"]


def lot_status(today: int, expiry_day: int, total_supply: int) -> LotStatus:
    """Mirrors CitrusHarvestToken.lotStatus: derived on read, never stored."""
    if today <= expiry_day:
        return "Active"
    return "Closed" if total_supply == 0 else "Expired"
