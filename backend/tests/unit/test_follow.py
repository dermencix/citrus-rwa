from typing import Any, cast

import pytest
from requests.exceptions import ConnectionError as RequestsConnectionError

from citrus.config import Settings
from citrus.indexer.ingest import IngestResult
from citrus.indexer.service import IndexRun, follow


def test_follow_backs_off_on_outage_and_recovers() -> None:
    down: Exception = RequestsConnectionError("down")
    outcomes: list[Exception | None] = [down, down, down, None, None]
    sleeps: list[float] = []

    def fake_index(*_: Any) -> IndexRun:
        outcome = outcomes.pop(0)
        if outcome is not None:
            raise outcome
        return IndexRun(ingest=IngestResult(), projected=0)

    settings = Settings(poll_interval_seconds=2.0)
    follow(cast(Any, None), cast(Any, None), settings, index=fake_index, sleep=sleeps.append, max_rounds=5)
    # 2 -> 4 -> 8 while down, back to the normal interval once it recovers.
    assert sleeps == [2.0, 4.0, 8.0, 2.0, 2.0]


def test_follow_does_not_hide_bugs() -> None:
    def broken_index(*_: Any) -> IndexRun:
        raise LookupError("handler bug")

    with pytest.raises(LookupError):
        follow(
            cast(Any, None),
            cast(Any, None),
            Settings(),
            index=broken_index,
            sleep=lambda _: None,
            max_rounds=3,
        )
