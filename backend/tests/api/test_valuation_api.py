"""/valuation/trees (§11.3, ADR-0008): latest basis on or before today, only rights a buyer still gets."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from citrus.db.models import Listing, Season, SimClockState, Trade, TreeValuation, ValuationBasis
from citrus.plan import valuation

SIM = 10**18


def _basis(db: Session, day: int, value: str) -> None:
    db.add(
        ValuationBasis(
            crop_id=1,
            as_of_day=day,
            as_of_date=date(2024, 9, 1),
            marketing_year=2026,
            model_version=valuation.MODEL_VERSION,
            input_hash="0x" + "ab" * 32,
            scenarios=12,
            price_years=[2022, 2023],
            value_per_kg=Decimal(value),
            tail_per_kg=Decimal("10"),
            discount_rate=Decimal("0.08"),
            max_age=40,
            share_bps=7000,
        )
    )


def _flows(day0: int, net_sim: int) -> list[list[object]]:
    # three seasons, cash on days 100, 465, 830
    return [[2026 + i, day0 + 365 * i, 50_000, str(net_sim * SIM)] for i in range(3)]


def _season(db: Session, state: str) -> None:
    db.add(
        Season(
            season_id=1,
            crop_id=1,
            marketing_year=2026,
            location_id=7,
            producer="0x" + "11" * 20,
            window_start_day=61,
            window_end_day=139,
            plan_deadline_day=47,
            daily_capacity=3,
            shelf_life_days=30,
            storage_class=1,
            state=state,
        )
    )


def _market(db: Session) -> None:
    seller, buyer = "0x" + "11" * 20, "0x" + "22" * 20
    db.add_all(
        [
            Listing(
                listing_id=1,
                seller=seller,
                asset_type="Tree",
                token_id=1,
                remaining=0,
                price_per_unit=Decimal(1200 * SIM),
                active=False,
                created_block=5,
            ),
            Listing(
                listing_id=2,
                seller=buyer,
                asset_type="Tree",
                token_id=1,
                remaining=1,
                price_per_unit=Decimal(2000 * SIM),
                active=True,
                created_block=9,
            ),
            Trade(
                block_number=6,
                log_index=0,
                tx_hash="0x" + "cd" * 32,
                listing_id=1,
                buyer=buyer,
                seller=seller,
                amount=1,
                total_price=Decimal(1200 * SIM),
                fee=Decimal(12 * SIM),
            ),
        ]
    )


def test_off_without_a_valuation(client: TestClient, db: Session) -> None:
    body = client.get("/valuation/trees").json()
    assert body["enabled"] is False and body["reason"] == "off" and body["label"] == "decision_support"
    assert client.get("/valuation/trees/1").json()["reason"] == "off"


def test_values_use_the_latest_known_basis_and_the_market(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=10))
    _basis(db, 0, "20")
    _basis(db, 50, "40")  # not known on day 10
    db.add_all(
        [
            TreeValuation(tree_id=1, as_of_day=0, crop_id=1, flows=_flows(100, 1000)),
            TreeValuation(tree_id=1, as_of_day=50, crop_id=1, flows=_flows(100, 9999)),
            TreeValuation(tree_id=2, as_of_day=0, crop_id=1, flows=_flows(100, 500)),
        ]
    )
    _market(db)
    db.commit()
    body = client.get("/valuation/trees").json()
    assert body["enabled"] is True and body["today"] == 10
    assert body["discount_rate"] == 0.08 and body["rates"] == [0.04, 0.08, 0.12]
    assert [b["as_of_day"] for b in body["bases"]] == [0]
    t1, t2 = body["trees"]
    flows = valuation.flows_of(_flows(100, 1000))
    assert int(t1["value"]) == valuation.present_value(flows, 10, 0.08)
    assert t1["basis_day"] == 0 and t1["first_year"] == 2026 and t1["seasons"] == 3
    v = [int(x["value"]) for x in t1["values"]]
    assert v[0] > v[1] > v[2]
    assert t1["listing_price"] == str(2000 * SIM) and t1["last_trade_price"] == str(1200 * SIM)
    assert t2["listing_price"] is None and t2["last_trade_price"] is None
    assert int(t2["value"]) == pytest.approx(int(t1["value"]) / 2, rel=1e-9)


def test_a_snapshotted_season_no_longer_counts(client: TestClient, db: Session) -> None:
    db.add(SimClockState(id=1, today=60))
    _basis(db, 50, "20")
    db.add(TreeValuation(tree_id=1, as_of_day=50, crop_id=1, flows=_flows(100, 1000)))
    _season(db, "Open")
    db.commit()
    open_ = client.get("/valuation/trees/1").json()
    assert [f["included"] for f in open_["flows"]] == [True, True, True]
    db.get(Season, 1).state = "Locked"  # type: ignore[union-attr]
    db.commit()
    body = client.get("/valuation/trees/1").json()
    assert body["basis"]["value_per_kg"] == 20.0
    assert [f["included"] for f in body["flows"]] == [False, True, True]
    assert body["tree"]["first_year"] == 2027 and body["tree"]["seasons"] == 2
    assert int(body["tree"]["value"]) < int(open_["tree"]["value"])
    kept = valuation.flows_of(_flows(100, 1000))[1:]
    assert int(body["tree"]["value"]) == valuation.present_value(kept, 60, 0.08)
    assert client.get("/valuation/trees/7").status_code == 404


def test_a_service_fee_is_shown_and_subtracted(client: TestClient, db: Session) -> None:
    """M11 (ADR-0013): a fixed-fee season's flow carries its fee, due on the plan deadline; the
    present value subtracts it there, and a fee larger than the share makes it negative."""
    db.add(SimClockState(id=1, today=10))
    _basis(db, 0, "20")
    fee = 1500 * SIM
    rows = [[2026, 100, 50_000, str(1000 * SIM), str(fee), 47]]
    db.add(TreeValuation(tree_id=1, as_of_day=0, crop_id=1, flows=rows))
    db.commit()
    body = client.get("/valuation/trees/1").json()
    [flow] = body["flows"]
    assert (flow["net"], flow["fee"], flow["fee_day"]) == (str(1000 * SIM), str(fee), 47)
    expected = valuation.present_value(valuation.flows_of(rows), 10, 0.08)
    assert int(flow["present"]) == expected == int(body["tree"]["value"]) < 0
