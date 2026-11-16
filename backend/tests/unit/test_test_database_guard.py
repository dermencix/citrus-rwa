"""The engine fixture drops the public schema; it must refuse anything but a separate test database."""

import pytest

from citrus.config import Settings
from tests.conftest import refuse_non_test_database

DEV = "postgresql+psycopg://citrus:citrus@127.0.0.1:5432/citrus"


@pytest.mark.parametrize(
    "test_url",
    [
        DEV,  # test URL copied from the development one
        "postgresql+psycopg://other:pw@127.0.0.1/citrus",  # same database, other user, default port
        "postgresql+psycopg://citrus:citrus@127.0.0.1:5432/citrus_e2e_copy",  # no "test" in the name
    ],
)
def test_refuses_development_or_unnamed_database(test_url: str) -> None:
    with pytest.raises(pytest.exit.Exception):
        refuse_non_test_database(Settings(database_url=DEV, test_database_url=test_url))


def test_allows_separate_test_database() -> None:
    refuse_non_test_database(
        Settings(
            database_url=DEV,
            test_database_url="postgresql+psycopg://citrus:citrus@127.0.0.1:5432/citrus_test",
        )
    )
