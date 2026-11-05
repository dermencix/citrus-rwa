import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.orm import Session

from citrus.db.models import AuthNonce, AuthSession, User


def utcnow() -> datetime:
    return datetime.now(UTC)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_nonce(s: Session, ttl_seconds: int) -> AuthNonce:
    now = utcnow()
    s.execute(delete(AuthNonce).where(AuthNonce.expires_at <= now))
    nonce = AuthNonce(nonce=secrets.token_hex(16), expires_at=now + timedelta(seconds=ttl_seconds))
    s.add(nonce)
    s.flush()
    return nonce


def consume_nonce(s: Session, nonce: str) -> bool:
    """Single use: the nonce is deleted whether or not it is still valid."""
    row = s.get(AuthNonce, nonce)
    if row is None:
        return False
    s.delete(row)
    s.flush()
    return row.expires_at > utcnow()


def create_session(s: Session, address: str, ttl_seconds: int) -> str:
    if s.get(User, address) is None:
        s.add(User(address=address))
        s.flush()
    token = secrets.token_urlsafe(32)
    s.add(
        AuthSession(
            token_hash=_hash(token), address=address, expires_at=utcnow() + timedelta(seconds=ttl_seconds)
        )
    )
    s.flush()
    return token


def session_address(s: Session, token: str) -> str | None:
    row = s.get(AuthSession, _hash(token))
    if row is None or row.expires_at <= utcnow():
        return None
    return row.address


def end_session(s: Session, token: str) -> None:
    s.execute(delete(AuthSession).where(AuthSession.token_hash == _hash(token)))
