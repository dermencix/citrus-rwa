"""Sign-In with Ethereum (EIP-4361): message parsing, building and validation.

Implemented directly instead of via a third-party package: the format is small and fixed, and this
keeps the web3/eth-account versions free.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from eth_account import Account
from eth_account.messages import encode_defunct

HEADER_SUFFIX = " wants you to sign in with your Ethereum account:"
ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
NONCE_RE = re.compile(r"^[A-Za-z0-9]{8,}$")
CHAIN_ID_RE = re.compile(r"^[1-9][0-9]{0,19}$")  # decimal, no sign, spaces or leading zeros
CLOCK_SKEW = timedelta(minutes=5)


class SiweError(ValueError):
    pass


@dataclass(frozen=True)
class SiweMessage:
    domain: str
    address: str
    uri: str
    chain_id: int
    nonce: str
    issued_at: datetime
    statement: str | None = None
    version: str = "1"
    expiration_time: datetime | None = None
    not_before: datetime | None = None
    request_id: str | None = None
    resources: list[str] = field(default_factory=list)

    def to_text(self) -> str:
        lines = [f"{self.domain}{HEADER_SUFFIX}", self.address, ""]
        if self.statement:
            lines += [self.statement, ""]
        lines += [
            f"URI: {self.uri}",
            f"Version: {self.version}",
            f"Chain ID: {self.chain_id}",
            f"Nonce: {self.nonce}",
            f"Issued At: {_iso(self.issued_at)}",
        ]
        if self.expiration_time:
            lines.append(f"Expiration Time: {_iso(self.expiration_time)}")
        if self.not_before:
            lines.append(f"Not Before: {_iso(self.not_before)}")
        if self.request_id:
            lines.append(f"Request ID: {self.request_id}")
        if self.resources:
            lines.append("Resources:")
            lines += [f"- {r}" for r in self.resources]
        return "\n".join(lines)


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _parse_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise SiweError(f"invalid timestamp: {value}") from exc
    if parsed.tzinfo is None:
        raise SiweError(f"timestamp without timezone: {value}")
    return parsed


REQUIRED_FIELDS = ("URI", "Version", "Chain ID", "Nonce", "Issued At")
OPTIONAL_FIELDS = ("Expiration Time", "Not Before", "Request ID")


class _Lines:
    def __init__(self, text: str):
        self.lines = text.split("\n")
        self.i = 0

    def peek(self) -> str | None:
        return self.lines[self.i] if self.i < len(self.lines) else None

    def take(self, what: str) -> str:
        line = self.peek()
        if line is None:
            raise SiweError(f"missing {what}")
        self.i += 1
        return line

    def blank(self, after: str) -> None:
        if self.take(f"blank line after {after}") != "":
            raise SiweError(f"expected a blank line after {after}")


def parse_message(text: str) -> SiweMessage:
    """Strict EIP-4361: the exact line layout `to_text` writes. Every field appears once, in the
    specified order; no extra, repeated or reordered lines and no extra blank lines. A lenient
    parser would let the signed text and the checked values differ (e.g. two `Chain ID` lines)."""
    lines = _Lines(text)
    header = lines.take("header")
    domain = header.removesuffix(HEADER_SUFFIX)
    if domain == header or not domain:
        raise SiweError("not a SIWE message")
    address = lines.take("address")
    if not ADDRESS_RE.match(address):
        raise SiweError("invalid address")
    lines.blank("address")

    statement = None
    if not (lines.peek() or "").startswith("URI: "):
        statement = lines.take("statement")
        if not statement:
            raise SiweError("unexpected blank line")
        lines.blank("statement")

    fields: dict[str, str] = {}
    for key in REQUIRED_FIELDS:
        line = lines.take(key)
        if not line.startswith(f"{key}: "):
            raise SiweError(f"expected {key}, got {line!r}")
        fields[key] = line.removeprefix(f"{key}: ")
    for key in OPTIONAL_FIELDS:
        line = lines.peek()
        if line is not None and line.startswith(f"{key}: "):
            fields[key] = line.removeprefix(f"{key}: ")
            lines.i += 1

    resources: list[str] = []
    if lines.peek() == "Resources:":
        lines.i += 1
        while (line := lines.peek()) is not None and line.startswith("- "):
            resources.append(line.removeprefix("- "))
            lines.i += 1
        if not resources:
            raise SiweError("empty resources")
    if (line := lines.peek()) is not None:
        raise SiweError(f"unexpected line: {line!r}")

    if fields["Version"] != "1":
        raise SiweError("unsupported version")
    if not NONCE_RE.match(fields["Nonce"]):
        raise SiweError("invalid nonce")
    if not CHAIN_ID_RE.match(fields["Chain ID"]):
        raise SiweError("invalid chain id")

    return SiweMessage(
        domain=domain,
        address=address,
        statement=statement,
        uri=fields["URI"],
        version=fields["Version"],
        chain_id=int(fields["Chain ID"]),
        nonce=fields["Nonce"],
        issued_at=_parse_time(fields["Issued At"]),
        expiration_time=_parse_time(fields["Expiration Time"]) if "Expiration Time" in fields else None,
        not_before=_parse_time(fields["Not Before"]) if "Not Before" in fields else None,
        request_id=fields.get("Request ID"),
        resources=resources,
    )


def validate_message(msg: SiweMessage, *, domain: str, uri: str, chain_id: int, now: datetime) -> None:
    """Checks everything except the nonce (stateful) and the signature."""
    if msg.domain != domain:
        raise SiweError("domain mismatch")
    if msg.uri != uri:
        raise SiweError("uri mismatch")
    if msg.version != "1":
        raise SiweError("unsupported version")
    if msg.chain_id != chain_id:
        raise SiweError("chain id mismatch")
    if msg.issued_at > now + CLOCK_SKEW:
        raise SiweError("issued in the future")
    if msg.expiration_time is not None and msg.expiration_time <= now:
        raise SiweError("message expired")
    if msg.not_before is not None and msg.not_before > now:
        raise SiweError("message not yet valid")


def recover_signer(text: str, signature: str) -> str:
    try:
        return Account.recover_message(encode_defunct(text=text), signature=signature).lower()
    except Exception as exc:  # malformed signatures raise assorted errors
        raise SiweError("invalid signature") from exc


def verify_signed_message(
    text: str, signature: str, *, domain: str, uri: str, chain_id: int, now: datetime
) -> SiweMessage:
    msg = parse_message(text)
    validate_message(msg, domain=domain, uri=uri, chain_id=chain_id, now=now)
    if recover_signer(text, signature) != msg.address.lower():
        raise SiweError("signature does not match address")
    return msg
