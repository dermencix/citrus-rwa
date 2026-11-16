from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct

from citrus.auth.siwe import HEADER_SUFFIX, SiweError, SiweMessage, parse_message, verify_signed_message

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


def test_parses_message_built_by_web_app() -> None:
    # Copied verbatim from web/src/lib/siwe.test.ts (WEB_MESSAGE): the browser uses toISOString(),
    # which has milliseconds; both sides must keep agreeing on the format.
    text = (
        "localhost:5173 wants you to sign in with your Ethereum account:\n"
        "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65\n"
        "\n"
        "Citrus simülasyonuna giriş.\n"
        "\n"
        "URI: http://localhost:5173\n"
        "Version: 1\n"
        "Chain ID: 31337\n"
        "Nonce: 0123456789abcdef0123456789abcdef\n"
        "Issued At: 2026-11-05T12:00:00.000Z\n"
        "Expiration Time: 2026-11-05T12:05:00.000Z"
    )
    msg = parse_message(text)
    assert msg.statement == "Citrus simülasyonuna giriş."
    assert msg.chain_id == 31337
    assert msg.issued_at == NOW
    assert msg.expiration_time == NOW + timedelta(minutes=5)


@pytest.mark.parametrize(
    "text", ["hello", "x wants you to sign in with your Ethereum account:\nnot-an-address\n"]
)
def test_rejects_garbage(text: str) -> None:
    with pytest.raises(SiweError):
        parse_message(text)


FULL = make_message(
    not_before=NOW - timedelta(minutes=1),
    request_id="req-1",
    resources=["https://example.test/a", "ipfs://b"],
).to_text()


def test_full_message_round_trips() -> None:
    msg = parse_message(FULL)
    assert msg.to_text() == FULL
    assert msg.request_id == "req-1" and msg.resources == ["https://example.test/a", "ipfs://b"]


def _swap(text: str, a: str, b: str) -> str:
    lines = text.split("\n")
    ia = next(i for i, line in enumerate(lines) if line.startswith(a))
    ib = next(i for i, line in enumerate(lines) if line.startswith(b))
    lines[ia], lines[ib] = lines[ib], lines[ia]
    return "\n".join(lines)


def _insert_after(text: str, prefix: str, line: str) -> str:
    lines = text.split("\n")
    i = next(i for i, x in enumerate(lines) if x.startswith(prefix))
    return "\n".join([*lines[: i + 1], line, *lines[i + 1 :]])


@pytest.mark.parametrize(
    "text",
    [
        # repeated fields: the old parser kept the last value (M2 review)
        _insert_after(FULL, "Chain ID: ", "Chain ID: 1"),
        _insert_after(FULL, "Nonce: ", "Nonce: zzzzzzzzzzzz"),
        _insert_after(FULL, "URI: ", "URI: http://evil.test"),
        _insert_after(FULL, "Request ID: ", "Request ID: req-2"),
        _insert_after(FULL, "Resources:", "Resources:"),
        # fields out of order
        _swap(FULL, "Version: ", "Chain ID: "),
        _swap(FULL, "URI: ", "Issued At: "),
        _swap(FULL, "Not Before: ", "Expiration Time: "),
        _swap(FULL, "Request ID: ", "Resources:"),
        # blank-line layout
        FULL.replace("\n\nURI: ", "\nURI: "),  # no blank line after the statement
        FULL.replace(f"{ACCOUNT.address}\n\n", f"{ACCOUNT.address}\n"),  # none after the address
        FULL.replace("\n\nURI: ", "\n\n\nURI: "),  # two blank lines
        FULL.replace(f"{ACCOUNT.address}\n\n", f"{ACCOUNT.address}\n\n\n"),
        FULL.replace("Version: 1\n", "Version: 1\n\n"),  # blank line between fields
        FULL + "\n",  # trailing newline
        "\n" + FULL,
        FULL.replace("Citrus'a giriş", "Citrus'a\ngiriş"),  # multi-line statement
        # other malformed lines
        FULL + "\nUnknown: x",
        FULL.replace("Resources:\n- https://example.test/a\n- ipfs://b", "Resources:"),
        FULL.replace("- ipfs://b", "ipfs://b"),
        FULL.replace("Chain ID: 31337", "Chain ID: 031337"),
        FULL.replace("Chain ID: 31337", "Chain ID: +31337"),
        FULL.replace("Chain ID: 31337", "Chain ID:  31337"),
        FULL.replace("Version: 1", "Version: 2"),
        FULL.replace("Nonce: ", "Nonce:"),
        FULL.replace(" wants you to sign in", " wants you to sign  in"),
        FULL.replace(f"localhost:5173{HEADER_SUFFIX}", HEADER_SUFFIX),  # empty domain
    ],
)
def test_rejects_non_canonical_layout(text: str) -> None:
    assert text != FULL
    with pytest.raises(SiweError):
        parse_message(text)


def test_duplicate_chain_id_is_not_signed_in() -> None:
    # Signed by the right account; a lenient parser would check the last Chain ID (31337).
    text = _insert_after(FULL, "Version: ", "Chain ID: 1")
    with pytest.raises(SiweError):
        verify_signed_message(text, sign(text), now=NOW, **EXPECTED)  # type: ignore[arg-type]
