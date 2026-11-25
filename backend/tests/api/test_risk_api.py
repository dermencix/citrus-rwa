"""/seasons/{id}/risk and /analytics/risk-calendar (M6.2): expected risk only, as of the played year."""

from datetime import date, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import HarvestRiskDay, PriceObservation, Season, SimClockState, WeatherDaily


def _season(db: Session) -> None:
    db.add(
        Season(
            season_id=1,
            crop_id=5,
            marketing_year=2026,
            location_id=7,
            producer="0x" + "11" * 20,
            window_start_day=30,
            window_end_day=32,
            plan_deadline_day=16,
            daily_capacity=1,
            shelf_life_days=20,
            storage_class=1,
            state="Locked",
        )
    )


def test_season_risk_off_and_on(client: TestClient, db: Session) -> None:
    _season(db)
    db.commit()
    body = client.get("/seasons/1/risk").json()
    assert body == {
        "season_id": 1,
        "enabled": False,
        "reason": "off",
        "label": "unvalidated_rule_model",
        "profile": None,
        "reference_from": None,
        "reference_to": None,
        "days": [],
    }
    for day, survival in ((30, "1"), (31, "0.95"), (32, "0.9")):
        db.add(
            HarvestRiskDay(
                crop_id=5,
                marketing_year=2026,
                day=day,
                profile="satsuma",
                survival=Decimal(survival),
                p_a=Decimal("0.5"),
                p_b=Decimal("0.3"),
                p_c=Decimal("0.2"),
                p_rain=Decimal("0.25"),
                p_frost=Decimal(0),
                p_crack=Decimal(0),
                reference_from=1990,
                reference_to=2023,
            )
        )
    db.commit()
    body = client.get("/seasons/1/risk").json()
    assert body["enabled"] is True and body["profile"] == "satsuma"
    assert (body["reference_from"], body["reference_to"]) == (1990, 2023)
    assert [d["survival"] for d in body["days"]] == [1.0, 0.95, 0.9]
    assert body["days"][0]["p_rain"] == 0.25
    assert client.get("/seasons/9/risk").status_code == 404


def test_risk_calendar_uses_only_years_before_the_played_one(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=10))
    db.commit()
    assert client.get("/analytics/risk-calendar").json()["reason"] == "synthetic_weather"
    db.add(
        PriceObservation(
            crop_id=1,
            grade=2,
            day=10,
            price_per_gram_wei=Decimal(1),
            source="halgov",
            real_date=date(1992, 9, 11),  # marketing year 1992 is being played
        )
    )
    d = date(1990, 9, 1)
    while d <= date(1993, 8, 31):
        frost = d == date(1993, 1, 5)  # in the played year: must not show
        db.add(
            WeatherDaily(
                location="kumluca",
                day=d,
                tmax=Decimal(20),
                tmin=Decimal(-3 if frost else 6),
                precipitation=Decimal(0),
                et0=Decimal(1),
                source="t",
            )
        )
        d += timedelta(days=1)
    db.commit()
    body = client.get("/analytics/risk-calendar").json()
    assert body["available"] is True
    assert (body["played_year"], body["reference_from"], body["reference_to"]) == (1992, 1990, 1991)
    assert body["weeks"][0]["start"] == "1992-09-01"
    assert body["today_week"] == 1  # 11 September: the second week
    assert all(w["p_frost"] == 0 for w in body["weeks"])
