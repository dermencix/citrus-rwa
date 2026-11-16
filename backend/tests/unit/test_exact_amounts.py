"""SIM-wei and grams are integers end to end (M2 review): no 28-digit Decimal rounding anywhere."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from citrus.db.models import ChainEvent, SimBalance
from citrus.domain.units import format_kg, format_sim
from citrus.indexer.handlers import ZERO_ADDRESS
from citrus.indexer.handlers.sim import transfer

A = "0x" + "aa" * 20
B = "0x" + "bb" * 20
BIG = 10**30 + 1  # 31 digits: past Decimal's default 28-digit precision


def _transfer(s: Session, sender: str, receiver: str, value: int) -> None:
    args = {"from": sender, "to": receiver, "value": str(value)}
    transfer(s, ChainEvent(contract="MockSIM", event_name="Transfer", args=args))
    s.flush()


def _balance(s: Session, account: str) -> int:
    row = s.get(SimBalance, account)
    return int(row.balance) if row else 0


def test_one_wei_on_a_huge_balance_is_kept(db: Session) -> None:
    _transfer(db, ZERO_ADDRESS, A, BIG)  # mint
    assert _balance(db, A) == BIG
    _transfer(db, A, B, 1)
    assert (_balance(db, A), _balance(db, B)) == (BIG - 1, 1)
    _transfer(db, ZERO_ADDRESS, A, 2**255)  # and once more near the top of uint256
    _transfer(db, B, A, 1)
    assert _balance(db, A) == BIG + 2**255
    assert _balance(db, B) == 0
    # Supply is conserved: the balances add up to everything minted, to the wei.
    total = sum(int(r.balance) for r in db.scalars(select(SimBalance)))
    assert total == BIG + 2**255
    db.commit()
    db.expire_all()
    assert _balance(db, A) == BIG + 2**255  # exact after a round trip through NUMERIC(78,0)


def test_terminal_formatting_is_exact() -> None:
    assert format_sim(BIG) == "1,000,000,000,000.0000 SIM"
    assert format_sim(10**30 + 10**14) == "1,000,000,000,000.0001 SIM"  # a Decimal division would drop it
    assert format_sim(-(15 * 10**17)) == "-1.5000 SIM"
    assert format_kg(73_470) == "73.470 kg"
    assert format_kg(2**64) == "18,446,744,073,709,551.616 kg"
    whole, rest = divmod(2**255, 10**18)
    assert format_sim(2**255) == f"{whole:,}.{rest // 10**14:04d} SIM"
