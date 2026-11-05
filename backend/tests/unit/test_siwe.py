from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct

from citrus.auth.siwe import SiweError, SiweMessage, parse_message, verify_signed_message

NOW = datetime(2026, 11, 5, 12, 0, tzinfo=UTC)
ACCOUNT = Account.from_key("0x" + "42" * 32)
EXPECTED = {"domain": "localhost:5173", "uri": "http://localhost:5173", "chain_id": 31337}


def make_message(**overrides: object) -> SiweMessage:
    msg = SiweMessage(
        domain="localhost:5173",
        address=ACCOUNT.address,
        statement="Citrus'a giriş yap.",
        uri="http://localhost:5173",
        chain_id=31337,
        nonce="abcdef0123456789",
        issued_at=NOW - timedelta(seconds=10),
        expiration_time=NOW + timedelta(minutes=10),
    )
    return replace(msg, **overrides)  # type: ignore[arg-type]


def sign(text: str) -> str:
    return "0x" + ACCOUNT.sign_message(encode_defunct(text=text)).signature.hex().removeprefix("0x")


def test_round_trip_and_valid_signature() -> None:
    text = make_message(resources=["https://example.test/a"]).to_text()
    parsed = parse_message(text)
    assert parsed.statement == "Citrus'a giriş yap."
    assert parsed.resources == ["https://example.test/a"]
    msg = verify_signed_message(text, sign(text), now=NOW, **EXPECTED)  # type: ignore[arg-type]
    assert msg.address == ACCOUNT.address


def test_message_without_statement_parses() -> None:
    text = make_message(statement=None).to_text()
    assert "\n\n\nURI" not in text
    assert parse_message(text).statement is None


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"domain": "evil.test"}, "domain mismatch"),
        ({"uri": "http://evil.test"}, "uri mismatch"),
        ({"chain_id": 1}, "chain id mismatch"),
        ({"expiration_time": NOW - timedelta(seconds=1)}, "expired"),
        ({"not_before": NOW + timedelta(minutes=1)}, "not yet valid"),
        ({"issued_at": NOW + timedelta(hours=1)}, "future"),
    ],
)
def test_rejects_invalid_fields(overrides: dict[str, object], error: str) -> None:
    text = make_message(**overrides).to_text()
    with pytest.raises(SiweError, match=error):
        verify_signed_message(text, sign(text), now=NOW, **EXPECTED)  # type: ignore[arg-type]


def test_rejects_signature_from_other_account() -> None:
    text = make_message().to_text()
    other = Account.from_key("0x" + "43" * 32)
    signature = "0x" + other.sign_message(encode_defunct(text=text)).signature.hex().removeprefix("0x")
    with pytest.raises(SiweError, match="does not match"):
        verify_signed_message(text, signature, now=NOW, **EXPECTED)  # type: ignore[arg-type]


def test_rejects_tampered_message() -> None:
    text = make_message().to_text()
    signature = sign(text)
    with pytest.raises(SiweError):
        verify_signed_message(text.replace("Nonce: abcdef", "Nonce: 000000"), signature, now=NOW, **EXPECTED)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "text", ["hello", "x wants you to sign in with your Ethereum account:\nnot-an-address\n"]
)
def test_rejects_garbage(text: str) -> None:
    with pytest.raises(SiweError):
        parse_message(text)
