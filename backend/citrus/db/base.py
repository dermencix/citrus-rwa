from typing import Any

from sqlalchemy import BigInteger, MetaData, Numeric
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator

# Contract integer types and their columns (M2 review; PostgreSQL integers are signed):
#   uint8 -> SmallInteger, uint16 -> Integer, uint32 -> BigInteger (days, counters),
#   uint64 / uint256 -> NUMERIC(78,0). A valid on-chain value must never stop the projector.
# SIM-wei and prices stay Decimal (API renders them as decimal strings).
Uint256 = Numeric(78, 0)
Uint32 = BigInteger


class UintInt(TypeDecorator[int]):
    """uint64 / uint256 integers (token and entity ids, grams) stored exactly as NUMERIC(78,0) and
    read back as Python ints, so code keeps doing integer arithmetic."""

    impl = Numeric(78, 0)
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        return None if value is None else int(value)

    def process_result_value(self, value: Any, dialect: Dialect) -> int | None:
        return None if value is None else int(value)


Grams = UintInt
UintId = UintInt

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
