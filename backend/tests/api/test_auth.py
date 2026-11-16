import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct
from eth_account.signers.local import LocalAccount
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from citrus.api.deps import SESSION_COOKIE, begin_snapshot, get_db
from citrus.auth.sessions import consume_nonce, is_serialization_failure, issue_nonce, utcnow
from citrus.auth.siwe import SiweMessage
from citrus.db.models import AuthSession, Crop, Orchard, RoleAssignment, Tree, User
from citrus.db.session import make_sessionmaker
from citrus.indexer.handlers.roles import ROLE_BY_HASH

PRODUCER = Account.from_key("0x" + "51" * 32)
STRANGER = Account.from_key("0x" + "52" * 32)
PRODUCER_ROLE_HASH = next(h for h, name in ROLE_BY_HASH.items() if name == "PRODUCER_ROLE")


def sign_in(
    client: TestClient,
    account: LocalAccount = PRODUCER,
    *,
    domain: str | None = None,
    nonce: str | None = None,
) -> Response:
    issued = client.get("/auth/nonce").json()
    msg = SiweMessage(
        domain=domain or issued["domain"],
        address=account.address,
        uri=issued["uri"],
        chain_id=issued["chain_id"],
        nonce=nonce or issued["nonce"],
        issued_at=utcnow(),
        expiration_time=utcnow() + timedelta(minutes=5),
    )
    text = msg.to_text()
    signature = "0x" + account.sign_message(encode_defunct(text=text)).signature.hex().removeprefix("0x")
    return client.post("/auth/verify", json={"message": text, "signature": signature})


def seed_tree_and_role(db: Session) -> None:
    db.add(Crop(crop_id=1, code="WASHINGTON", name="Portakal", variety="Washington"))
    db.add(Orchard(orchard_id=1, name="Test", location_id=7, region="Kumluca", producer_address="0x00"))
    db.flush()
    db.add(Tree(tree_id=1, orchard_id=1, crop_id=1, planting_year=2012, expected_yield_kg=80))
    db.add(
        RoleAssignment(
            contract="CitrusSeasonManager",
            role=PRODUCER_ROLE_HASH,
            account=PRODUCER.address.lower(),
            role_name="PRODUCER_ROLE",
        )
    )
    db.commit()


def test_sign_in_sets_http_only_cookie_and_reports_roles(client: TestClient, db: Session) -> None:
    seed_tree_and_role(db)
    response = sign_in(client)
    assert response.status_code == 200, response.text
    assert response.json()["roles"] == [{"contract": "CitrusSeasonManager", "role": "PRODUCER_ROLE"}]
    cookie = response.headers["set-cookie"]
    assert SESSION_COOKIE in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()

    me = client.get("/auth/me").json()
    assert me["address"] == PRODUCER.address.lower()


def test_nonce_is_single_use(client: TestClient) -> None:
    nonce = client.get("/auth/nonce").json()["nonce"]
    assert sign_in(client, nonce=nonce).status_code == 200
    replay = sign_in(client, nonce=nonce)
    assert replay.status_code == 401
    assert "nonce" in replay.json()["detail"]


def test_rejects_unknown_nonce_and_wrong_domain(client: TestClient) -> None:
    assert sign_in(client, nonce="deadbeefdeadbeef").status_code == 401
    assert sign_in(client, domain="evil.test").status_code == 401


def test_logout_ends_session(client: TestClient) -> None:
    assert sign_in(client).status_code == 200
    assert client.get("/auth/me").status_code == 200
    assert client.post("/auth/logout").status_code == 204
    assert client.get("/auth/me").status_code == 401


def test_farm_operation_requires_producer_role(client: TestClient, db: Session) -> None:
    seed_tree_and_role(db)
    body = {"day": 12, "operation_type": "irrigation", "quantity": "40 L", "cost_wei": "1500000000000000000"}

    assert client.post("/trees/1/farm-operations", json=body).status_code == 401

    assert sign_in(client, account=STRANGER).status_code == 200
    assert client.post("/trees/1/farm-operations", json=body).status_code == 403

    client.cookies.clear()
    assert sign_in(client, account=PRODUCER).status_code == 200
    created = client.post("/trees/1/farm-operations", json=body)
    assert created.status_code == 201, created.text
    assert created.json()["cost_wei"] == "1500000000000000000"
    assert created.json()["created_by"] == PRODUCER.address.lower()

    listed = client.get("/trees/1/farm-operations").json()
    assert [op["operation_type"] for op in listed] == ["irrigation"]


def test_report_evidence_returns_stable_hash(client: TestClient, db: Session) -> None:
    seed_tree_and_role(db)
    assert sign_in(client).status_code == 200
    body = {"season_id": 1, "tree_id": 1, "grams": 73_470, "grade": 1, "document": {"slip": "K-2026-001"}}
    first = client.post("/report-evidence", json=body)
    second = client.post("/report-evidence", json=body)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()


def test_out_of_range_inputs_are_rejected_not_crashed(client: TestClient, db: Session) -> None:
    """Values outside the contract's integer ranges are a 422, never a database error (500)."""
    seed_tree_and_role(db)
    assert sign_in(client, account=PRODUCER).status_code == 200
    body = {"day": 2**32, "operation_type": "irrigation"}  # SimClock days are uint32
    assert client.post("/trees/1/farm-operations", json=body).status_code == 422
    body["day"] = 2**31  # fits uint32: accepted although it is past a signed 32-bit integer
    assert client.post("/trees/1/farm-operations", json=body).status_code == 201
    assert client.get("/trees/1/farm-operations").json()[0]["day"] == 2**31

    for path in ("/trees/{}", "/lots/{}", "/seasons/{}", "/reports/{}", "/listings/{}"):
        assert client.get(path.format(2**256)).status_code == 422, path
        assert client.get(path.format(2**255)).status_code == 404, path  # in range, just unknown
    assert client.get("/analytics/forecast", params={"crop_id": 2**16}).status_code == 422
    evidence = {"season_id": 1, "tree_id": 1, "grams": 2**64, "grade": 1, "document": {}}
    assert client.post("/report-evidence", json=evidence).status_code == 422


def signed_body(issued: dict[str, Any], account: LocalAccount = PRODUCER) -> dict[str, str]:
    msg = SiweMessage(
        domain=issued["domain"],
        address=account.address,
        uri=issued["uri"],
        chain_id=issued["chain_id"],
        nonce=issued["nonce"],
        issued_at=utcnow(),
        expiration_time=utcnow() + timedelta(minutes=5),
    )
    text = msg.to_text()
    signature = "0x" + account.sign_message(encode_defunct(text=text)).signature.hex().removeprefix("0x")
    return {"message": text, "signature": signature}


def test_second_consumer_of_a_nonce_gets_a_serialization_failure(engine: Engine, db: Session) -> None:
    """Why `/auth/verify` retries: under REPEATABLE READ the loser of a nonce race cannot just see
    zero deleted rows; PostgreSQL reports 40001."""
    nonce = issue_nonce(db, 60).nonce
    db.commit()
    factory = make_sessionmaker(engine)
    with factory() as first, factory() as second:
        begin_snapshot(first)
        begin_snapshot(second)
        second.execute(select(1))  # second's snapshot predates first's commit
        assert consume_nonce(first, nonce)
        first.commit()
        with pytest.raises(DBAPIError) as failure:
            consume_nonce(second, nonce)
        assert is_serialization_failure(failure.value)
        second.rollback()
        begin_snapshot(second)
        assert not consume_nonce(second, nonce)  # a fresh snapshot sees it gone


def test_concurrent_sign_ins_with_one_nonce(client: TestClient, engine: Engine, db: Session) -> None:
    """M2 review: two overlapping requests with one signed message used to end in a 500
    (SerializationFailure). Exactly one signs in; the other gets a 401."""
    body = signed_body(client.get("/auth/nonce").json())
    both_have_snapshots = threading.Barrier(2, timeout=10)

    def overlapping_db() -> Iterator[Session]:
        session = make_sessionmaker(engine)()
        begin_snapshot(session)
        session.execute(select(1))  # take the snapshot, then wait for the other request's
        both_have_snapshots.wait()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    app: FastAPI = client.app  # type: ignore[assignment]
    app.dependency_overrides[get_db] = overlapping_db
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda _: client.post("/auth/verify", json=body), range(2)))

    assert sorted(r.status_code for r in responses) == [200, 401], [r.text for r in responses]
    loser = next(r for r in responses if r.status_code == 401)
    assert "nonce" in loser.json()["detail"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(AuthSession)) == 1


def test_concurrent_first_sign_ins_of_one_address(client: TestClient, engine: Engine, db: Session) -> None:
    """Two nonces, one new address, overlapping: both sign in; the user row is created once."""
    bodies = [signed_body(client.get("/auth/nonce").json()) for _ in range(2)]
    both_have_snapshots = threading.Barrier(2, timeout=10)

    def overlapping_db() -> Iterator[Session]:
        session = make_sessionmaker(engine)()
        begin_snapshot(session)
        session.execute(select(1))
        both_have_snapshots.wait()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    app: FastAPI = client.app  # type: ignore[assignment]
    app.dependency_overrides[get_db] = overlapping_db
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda b: client.post("/auth/verify", json=b), bodies))

    assert [r.status_code for r in responses] == [200, 200], [r.text for r in responses]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(User)) == 1
    assert db.scalar(select(func.count()).select_from(AuthSession)) == 2
