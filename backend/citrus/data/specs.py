"""Pure scenario-facing specs for real data (no database imports), shared by the scenario loader
and `citrus.data.series`."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_KINDS = ("conventional", "good_practice")  # organic is a different market (ADR-0003)


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MarketSeriesSpec(_Spec):
    """Which hal.gov.tr rows stand for one scenario crop: any of `products`, restricted to
    `varieties` if given (empty = every variety), and to `kinds`."""

    products: tuple[str, ...] = Field(min_length=1)
    varieties: tuple[str, ...] = ()
    kinds: tuple[str, ...] = DEFAULT_KINDS
    # USDA PSD commodity whose national supply stands for this crop (M6.1 supply features):
    # oranges | mandarins | lemons | grapefruit; None = no annual supply series (e.g. pomegranate).
    supply: Literal["oranges", "mandarins", "lemons", "grapefruit"] | None = None

    def describe(self) -> str:
        """Which national Hal series stands for the crop, in the app's language (UI, data cards)."""
        if not self.varieties:
            return f"hal.gov.tr ulusal ortalaması: {', '.join(self.products)} (tüm çeşitler)"
        # hal.gov.tr lists a single-variety product with the product's own name as the variety
        # (PORTAKAL WASHİNGTON / PORTAKAL WASHİNGTON): such a product is shown bare, and the other
        # varieties are shown with the products they qualify.
        own = [p for p in self.products if p in self.varieties]
        others = [p for p in self.products if p not in own]
        rest = [v for v in self.varieties if v not in own]
        parts = [f"{p} ({', '.join(rest)} çeşidi)" if rest else p for p in others] + own
        return f"hal.gov.tr ulusal ortalaması: {', '.join(parts)}"


class WeatherRule(_Spec):
    """Season weather factor = 1 - frost*frost_days - heat*flower_heat_days + rain*clip(rain_ratio-1),
    clipped to [floor, cap] (ADR-0003)."""

    frost_per_day: float = Field(default=0.02, ge=0)
    heat_per_day: float = Field(default=0.04, ge=0)
    rain_weight: float = Field(default=0.10, ge=0)
    floor: float = 0.6
    cap: float = 1.25


class PriceSourceSpec(_Spec):
    """`model`: M4's synthetic prices. `replay`: scenario day d uses the real week of
    `replay_start + d`. `bootstrap`: each marketing year replays a real year picked by the seed."""

    mode: Literal["model", "replay", "bootstrap"] = "model"
    replay_start: date | None = None
    bootstrap_years: tuple[int, ...] = ()  # marketing years to draw from; empty = all complete ones
    base_month: date = date(2026, 10, 1)
    min_weekly_volume_t: Decimal = Decimal(20)


class WeatherSourceSpec(_Spec):
    """`model`: M4's random season weather. `replay`: the scenario's seasons take the real weather of
    `years` in order (cycling), turned into a factor by `rule`. `dates` (M6.2): every day takes the
    weather of the real date its price replays, and a season's factor comes from that real marketing
    year, so weather and prices always come from the same year (`years` is not used)."""

    mode: Literal["model", "replay", "dates"] = "model"
    location: str = "kumluca"
    years: tuple[int, ...] = ()
    rule: WeatherRule = WeatherRule()
