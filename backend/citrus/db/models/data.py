"""Real-world market and weather data (M5, ADR-0003). Off-chain, rebuilt from the raw file cache by
`citrus data ingest`; never written by the API."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from citrus.db.base import Base
from citrus.db.models.offchain import JsonB

Price = Numeric(14, 4)  # TL per unit, as published
Volume = Numeric(18, 2)  # traded quantity in the row's unit
Measure = Numeric(8, 2)  # weather values (degC, mm)


class DataFile(Base):
    """One raw file in `data/raw/`, and whether its current content has been ingested."""

    __tablename__ = "data_files"

    source: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64))
    rows: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20))  # ingested | empty | failed
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MarketPrice(Base):
    """One published wholesale price row. hal.gov.tr gives a volume-weighted average and the traded
    volume; the Antalya bulletin gives only a low/high range."""

    __tablename__ = "market_prices"
    __table_args__ = (UniqueConstraint("source", "trade_date", "product", "variety", "kind", "unit"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(20), index=True)  # halgov | antalya
    trade_date: Mapped[date] = mapped_column(index=True)
    product: Mapped[str] = mapped_column(String(80), index=True)
    variety: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(20))  # conventional | good_practice | organic | unknown
    unit: Mapped[str] = mapped_column(String(10))
    avg_price: Mapped[Decimal | None] = mapped_column(Price)
    low_price: Mapped[Decimal | None] = mapped_column(Price)
    high_price: Mapped[Decimal | None] = mapped_column(Price)
    volume: Mapped[Decimal | None] = mapped_column(Volume)
    excluded: Mapped[bool] = mapped_column(Boolean, default=False)  # failed a cross-row check
    raw_file: Mapped[str] = mapped_column(String(200))


class WeatherDaily(Base):
    __tablename__ = "weather_daily"

    location: Mapped[str] = mapped_column(String(30), primary_key=True)
    day: Mapped[date] = mapped_column(primary_key=True)
    tmax: Mapped[Decimal | None] = mapped_column(Measure)
    tmin: Mapped[Decimal | None] = mapped_column(Measure)
    precipitation: Mapped[Decimal | None] = mapped_column(Measure)
    et0: Mapped[Decimal | None] = mapped_column(Measure)
    source: Mapped[str] = mapped_column(String(20))


class WeatherHourly(Base):
    """Hourly reanalysis weather (M6.2, ADR-0005): the on-tree frost rule needs hours below a
    threshold, not just the daily minimum. `ts` is UTC."""

    __tablename__ = "weather_hourly"

    location: Mapped[str] = mapped_column(String(30), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=False), primary_key=True)
    temperature: Mapped[Decimal | None] = mapped_column(Measure)
    precipitation: Mapped[Decimal | None] = mapped_column(Measure)
    source: Mapped[str] = mapped_column(String(20))


class CpiMonthly(Base):
    """Consumer price index (TÜİK TÜFE) used to turn nominal TL into base-month TL."""

    __tablename__ = "cpi_monthly"

    month: Mapped[date] = mapped_column(primary_key=True)  # first day of the month
    index: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    source: Mapped[str] = mapped_column(String(60))


class FxDaily(Base):
    """ECB reference rates (M6.1): euro against the US dollar and the Turkish lira, per business day."""

    __tablename__ = "fx_daily"

    day: Mapped[date] = mapped_column(primary_key=True)
    eur_usd: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))
    eur_try: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))
    usd_try: Mapped[Decimal | None] = mapped_column(Numeric(14, 6))
    source: Mapped[str] = mapped_column(String(20))


class SupplyAnnual(Base):
    """Annual supply balance per commodity and marketing year (M6.1): USDA PSD, Turkey's citrus.
    Latest revision only; `revised` is when the row last changed (ADR-0004)."""

    __tablename__ = "supply_annual"

    source: Mapped[str] = mapped_column(String(20), primary_key=True)
    commodity: Mapped[str] = mapped_column(String(30), primary_key=True)
    market_year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    attribute: Mapped[str] = mapped_column(String(20), primary_key=True)
    value_kt: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    revised: Mapped[date | None]


class DataIssue(Base):
    """A row or file that failed a validation rule. Kept for the data-quality report; the offending
    values never reach a series."""

    __tablename__ = "data_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(20), index=True)
    day: Mapped[date | None]
    rule: Mapped[str] = mapped_column(String(40), index=True)
    severity: Mapped[str] = mapped_column(String(10))  # info | warning | critical
    detail: Mapped[dict[str, Any]] = mapped_column(JsonB)
    raw_file: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
