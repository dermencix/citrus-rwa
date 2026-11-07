"""/ml/evaluation and /analytics/forecast: the as-of forecast shown on a scenario day."""

import math
from datetime import date, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import Crop, MlEvaluation, PriceForecast, PriceObservation, SimClockState

START = date(2024, 9, 1)  # scenario day 0 replays this date (a Sunday)
B = 25 * 10**15  # grade-B price, wei per gram


def _evaluation(db: Session) -> int:
    ev = MlEvaluation(
        data_hash="0x" + "ab" * 32,
        config={"periods": {"validation": [2021, 2022], "test": [2023, 2025]}, "cutoffs": ["2023-12-31"]},
        metrics=[
            {
                "family": "naive_seasonal",
                "horizon": 1,
                "period": "test",
                "crop": "ALL",
                "n": 10,
                "mae": 1.5,
                "mape": 7.0,
                "skill": 0.1,
                "coverage80": 0.8,
                "coverage90": 0.9,
                "width80": 20.0,
                "pinball": 0.01,
            }
        ],
        selected={"1": "naive_seasonal", "4": "catboost"},
    )
    db.add(ev)
    db.flush()
    return ev.id


def _forecast(ev: int, origin: date, horizon: int, family: str, q50: float) -> PriceForecast:
    def d(v: float) -> Decimal:
        return Decimal(str(v))

    return PriceForecast(
        evaluation_id=ev,
        crop_code="WASHINGTON",
        origin_week=origin,
        horizon_weeks=horizon,
        family=family,
        cutoff=date(2023, 12, 31),
        origin_real=Decimal("25.0000"),
        q05=d(q50 - 0.2),
        q10=d(q50 - 0.1),
        q50=d(q50),
        q90=d(q50 + 0.1),
        q95=d(q50 + 0.2),
        actual=None,
    )


def _prices(db: Session, days: range, real: bool = True) -> None:
    for day in days:
        db.add(
            PriceObservation(
                crop_id=1,
                grade=2,
                day=day,
                price_per_gram_wei=Decimal(B),
                source="halgov" if real else "sim:test",
                real_date=START + timedelta(days=day) if real else None,
            )
        )


def test_evaluation_is_null_before_any_run(client: TestClient, db: Session) -> None:
    assert client.get("/ml/evaluation").json() is None


def test_evaluation_returns_the_latest_run(client: TestClient, db: Session) -> None:
    _evaluation(db)
    db.commit()
    body = client.get("/ml/evaluation").json()
    assert body["selected"] == {"1": "naive_seasonal", "4": "catboost"}
    assert body["periods"]["test"] == [2023, 2025]
    assert body["metrics"][0]["mae"] == 1.5


def test_forecast_uses_the_last_complete_week_and_the_selected_family(
    client: TestClient, db: Session
) -> None:
    db.add(Crop(crop_id=1, code="WASHINGTON", name="Portakal", variety="Washington"))
    db.add(SimClockState(id=1, today=20))
    _prices(db, range(0, 30))
    ev = _evaluation(db)
    # Day 20 = 2024-09-21 (Saturday, week of 2024-09-16): last complete week is 2024-09-09.
    for origin in (date(2024, 9, 2), date(2024, 9, 9), date(2024, 9, 16)):
        db.add(_forecast(ev, origin, 1, "naive_seasonal", 0.05))
        db.add(_forecast(ev, origin, 1, "ridge", 0.5))  # not selected: ignored
        db.add(_forecast(ev, origin, 4, "catboost", -0.1))
    db.commit()
    body = client.get("/analytics/forecast", params={"crop_id": 1}).json()
    assert body["available"] is True
    assert body["day"] == 20
    assert body["real_date"] == "2024-09-21"
    assert body["origin_week"] == "2024-09-09"
    assert body["origin_day"] == 20 + (date(2024, 9, 12) - date(2024, 9, 21)).days
    assert body["origin_price_per_gram"] == str(B)
    h1, h4 = body["points"]
    assert (h1["horizon"], h1["family"], h4["horizon"], h4["family"]) == (1, "naive_seasonal", 4, "catboost")
    assert h1["target_day"] == 20 + (date(2024, 9, 19) - date(2024, 9, 21)).days
    assert h4["target_day"] == 20 + (date(2024, 10, 10) - date(2024, 9, 21)).days
    assert int(h1["q50"]) == int(Decimal(B) * Decimal(math.exp(0.05)))
    assert int(h4["q10"]) == int(Decimal(B) * Decimal(math.exp(-0.2)))
    assert int(h1["q05"]) < int(h1["q10"]) < int(h1["q50"]) < int(h1["q90"]) < int(h1["q95"])


def test_forecast_reasons(client: TestClient, db: Session) -> None:
    db.add(Crop(crop_id=1, code="WASHINGTON", name="Portakal", variety="Washington"))
    db.add(SimClockState(id=1, today=60))
    db.commit()
    assert client.get("/analytics/forecast", params={"crop_id": 1}).json()["reason"] == "no_evaluation"
    ev = _evaluation(db)
    db.add(_forecast(ev, date(2024, 9, 2), 1, "naive_seasonal", 0.0))
    _prices(db, range(0, 5), real=False)
    _prices(db, range(55, 61))
    db.commit()
    # Day 60 = 2024-10-31; the only forecast origin (2024-09-02) is weeks old.
    assert client.get("/analytics/forecast", params={"crop_id": 1}).json()["reason"] == "off_season"
    assert client.get("/analytics/forecast", params={"crop_id": 1, "day": 3}).json()["reason"] == (
        "synthetic_prices"
    )
    assert client.get("/analytics/forecast", params={"crop_id": 1, "day": 40}).json()["reason"] == "no_price"
    assert client.get("/analytics/forecast", params={"crop_id": 9}).status_code == 404
    # A future day would reveal its planned origin price.
    assert client.get("/analytics/forecast", params={"crop_id": 1, "day": 61}).status_code == 400
