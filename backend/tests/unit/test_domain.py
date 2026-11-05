from datetime import date

import pytest

from citrus.api.routers.seasons import evidence_hash
from citrus.api.views import season_label, tree_label, wei
from citrus.chain.registry import to_json_value
from citrus.domain.calendar import date_to_day, day_to_date
from citrus.domain.lots import lot_status


@pytest.mark.parametrize(
    ("today", "supply", "expected"),
    [(134, 10, "Active"), (135, 10, "Expired"), (135, 0, "Closed"), (0, 0, "Active")],
)
def test_lot_status_matches_contract(today: int, supply: int, expected: str) -> None:
    assert lot_status(today, expiry_day=134, total_supply=supply) == expected


def test_calendar_round_trip() -> None:
    start = date(2026, 9, 1)
    assert day_to_date(start, 100) == date(2026, 12, 10)
    assert date_to_day(start, date(2026, 12, 10)) == 100


def test_labels() -> None:
    assert tree_label(42) == "TREE-0042"
    assert season_label(2026) == "2026/27"
    assert season_label(2099) == "2099/00"


def test_wei_never_uses_exponent() -> None:
    from decimal import Decimal

    assert wei(Decimal("1.2E+21")) == "1200000000000000000000"


def test_evidence_hash_is_key_order_independent() -> None:
    a = evidence_hash({"tree_id": 1, "grams": 73_470, "document": {"scale": "S-1", "slip": 7}})
    b = evidence_hash({"document": {"slip": 7, "scale": "S-1"}, "grams": 73_470, "tree_id": 1})
    assert a == b
    assert a.startswith("0x") and len(a) == 66


def test_to_json_value_handles_structs_arrays_and_bytes() -> None:
    abi = {
        "type": "tuple",
        "components": [
            {"name": "amount", "type": "uint256"},
            {"name": "who", "type": "address"},
            {"name": "tag", "type": "bytes32"},
            {"name": "ids", "type": "uint256[]"},
        ],
    }
    value = (2**200, "0xAbC0000000000000000000000000000000000001", b"\x01" * 32, [1, 2])
    assert to_json_value(value, abi) == {
        "amount": str(2**200),
        "who": "0xabc0000000000000000000000000000000000001",
        "tag": "0x" + "01" * 32,
        "ids": ["1", "2"],
    }
