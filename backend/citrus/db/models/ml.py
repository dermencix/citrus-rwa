"""Price forecasts and their evaluation (M6.1, ADR-0004). Off-chain, written only by `citrus ml run`;
the API reads them. Each run keeps its own rows, so earlier evaluations stay comparable."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, SmallInteger, String, func
from sqlalchemy.orm import Mapped, mapped_column

from citrus.db.base import Base
from citrus.db.models.offchain import JsonB

LogRatio = Numeric(12, 6)


class MlEvaluation(Base):
    __tablename__ = "ml_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    data_hash: Mapped[str] = mapped_column(String(66))
    config: Mapped[dict[str, Any]] = mapped_column(JsonB)
    metrics: Mapped[list[dict[str, Any]]] = mapped_column(JsonB)
    selected: Mapped[dict[str, str]] = mapped_column(JsonB)  # horizon (weeks, as text) -> family


class PriceForecast(Base):
    """One forecast made at `origin_week` with the model of `cutoff`; quantiles of log(p[t+h] / p[t])."""

    __tablename__ = "price_forecasts"

    evaluation_id: Mapped[int] = mapped_column(
        ForeignKey("ml_evaluations.id", ondelete="CASCADE"), primary_key=True
    )
    crop_code: Mapped[str] = mapped_column(String(40), primary_key=True)
    origin_week: Mapped[date] = mapped_column(primary_key=True)
    horizon_weeks: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    family: Mapped[str] = mapped_column(String(30), primary_key=True)
    cutoff: Mapped[date]
    origin_real: Mapped[Decimal] = mapped_column(Numeric(14, 4))  # base-month TL/kg
    q05: Mapped[Decimal] = mapped_column(LogRatio)
    q10: Mapped[Decimal] = mapped_column(LogRatio)
    q50: Mapped[Decimal] = mapped_column(LogRatio)
    q90: Mapped[Decimal] = mapped_column(LogRatio)
    q95: Mapped[Decimal] = mapped_column(LogRatio)
    actual: Mapped[Decimal | None] = mapped_column(LogRatio)  # realized log ratio, if known
