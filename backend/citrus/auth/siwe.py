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


def parse_message(text: str) -> SiweMessage:
    lines = text.split("\n")
    if len(lines) < 7 or not lines[0].endswith(HEADER_SUFFIX):
        raise SiweError("not a SIWE message")
    domain = lines[0].removesuffix(HEADER_SUFFIX)
    address = lines[1]
    if not ADDRESS_RE.match(address):
        raise SiweError("invalid address")

    try:
        uri_index = next(i for i, line in enumerate(lines) if line.startswith("URI: "))
    except StopIteration as exc:
        raise SiweError("missing URI") from exc
    statement_lines = [line for line in lines[2:uri_index] if line]
    statement = "\n".join(statement_lines) or None

    fields: dict[str, str] = {}
    resources: list[str] = []
    in_resources = False
    for line in lines[uri_index:]:
        if in_resources:
            if not line.startswith("- "):
                raise SiweError("invalid resource line")
            resources.append(line[2:])
        elif line == "Resources:":
            in_resources = True
        else:
            key, sep, value = line.partition(": ")
            if not sep:
                raise SiweError(f"invalid line: {line!r}")
            fields[key] = value

    for required in ("URI", "Version", "Chain ID", "Nonce", "Issued At"):
        if required not in fields:
            raise SiweError(f"missing {required}")
    if not NONCE_RE.match(fields["Nonce"]):
        raise SiweError("invalid nonce")
    try:
        chain_id = int(fields["Chain ID"])
    except ValueError as exc:
        raise SiweError("invalid chain id") from exc

    return SiweMessage(
        domain=domain,
        address=address,
        statement=statement,
        uri=fields["URI"],
        version=fields["Version"],
        chain_id=chain_id,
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
