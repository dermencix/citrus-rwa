"""/seasons/{id}/plan (M6.4): the recommendation as of the season's opening, tracking only after it."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import (
    HarvestRecommendation,
    HarvestRecommendationDay,
    Season,
    SimClockState,
    TreeSeason,
)
from citrus.plan.demo import demo_rows

OWNER = "0x" + "22" * 20


def _season(db: Session, state: str = "Locked") -> None:
    db.add(
        Season(
            season_id=1,
            crop_id=5,
            marketing_year=2026,
            location_id=7,
            producer="0x" + "11" * 20,
            window_start_day=30,
            window_end_day=39,
            plan_deadline_day=16,
            daily_capacity=2,
            shelf_life_days=20,
            storage_class=1,
            state=state,
        )
    )


def _recommendation(db: Session, *, as_of_day: int = 0, realized: bool = False) -> None:
    rec, days = demo_rows(5, 2026, 30, 39)
    rec["as_of_day"] = as_of_day
    if realized:
        rec["realized"] = [[d, float(d - 20)] for d in range(30, 40)]  # 10 .. 19, best = last day
    db.add(HarvestRecommendation(**rec))
    db.add_all(HarvestRecommendationDay(**d) for d in days)


def test_off_and_not_yet(client: TestClient, db: Session) -> None:
    _season(db)
    db.add(SimClockState(id=1, today=5))
    db.commit()
    body = client.get("/seasons/1/plan").json()
    assert body["enabled"] is False and body["reason"] == "off"
    assert body["label"] == "decision_support"
    _recommendation(db, as_of_day=9)
    db.commit()
    body = client.get("/seasons/1/plan").json()
    assert body["reason"] == "not_yet" and body["days"] == [] and body["splits"] == []
    assert client.get("/seasons/9/plan").status_code == 404


def test_recommendation_without_tracking_before_the_season_ends(client: TestClient, db: Session) -> None:
    _season(db)
    _recommendation(db, realized=True)
    db.commit()
    body = client.get("/seasons/1/plan").json()
    assert body["enabled"] is True and body["source"] == "demo"
    assert [d["day"] for d in body["days"]] == list(range(30, 40))
    assert [s["lam"] for s in body["splits"]] == [0, 0.25, 0.5, 1, 2]
    for s in body["splits"]:
        assert abs(sum(x["share"] for x in s["days"]) - 1) < 1e-5
        assert all(30 <= x["day"] <= 39 for x in s["days"])
    assert body["model"]["scenarios"] == 20
    assert body["tracking"] is None  # Locked: realized values stay hidden


def test_tracking_after_finalization(client: TestClient, db: Session) -> None:
    _season(db, state="Finalized")
    _recommendation(db, realized=True)
    db.add_all(
        [
            TreeSeason(season_id=1, tree_id=1, beneficiary=OWNER, planned=True, harvest_day=30),
            TreeSeason(season_id=1, tree_id=2, beneficiary=OWNER, planned=True, harvest_day=34),
            TreeSeason(season_id=1, tree_id=3, beneficiary="0x" + "33" * 20, planned=True, harvest_day=39),
        ]
    )
    db.commit()
    track = client.get(f"/seasons/1/plan?account={OWNER.upper().replace('0X', '0x')}").json()["tracking"]
    assert track["earliest"] == 10 and track["best"] == 19 and track["best_day"] == 39
    assert track["chosen_all"] == (10 + 14 + 19) / 3
    assert track["chosen_mine"] == 12
    plan = client.get("/seasons/1/plan").json()
    for s in plan["splits"]:
        expected = sum(x["share"] * (x["day"] - 20) for x in s["days"])
        assert abs(track["splits"][f"{s['lam']:g}"] - expected) < 1e-9
    assert plan["tracking"]["chosen_mine"] is None
