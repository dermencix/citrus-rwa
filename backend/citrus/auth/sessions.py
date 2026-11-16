import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from citrus.db.models import AuthNonce, AuthSession, User

SERIALIZATION_FAILURE = "40001"  # SQLSTATE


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
    """Single use: the nonce is deleted whether or not it is still valid. One atomic statement; a
    concurrent consumer of the same nonce under REPEATABLE READ gets a serialization failure
    (`is_serialization_failure`) instead of a second success."""
    expires_at = s.execute(
        delete(AuthNonce).where(AuthNonce.nonce == nonce).returning(AuthNonce.expires_at)
    ).scalar_one_or_none()
    return expires_at is not None and expires_at > utcnow()


def is_serialization_failure(exc: DBAPIError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == SERIALIZATION_FAILURE


def create_session(s: Session, address: str, ttl_seconds: int) -> str:
    # Two first sign-ins of one address may race: no primary-key error (under REPEATABLE READ the
    # loser gets a serialization failure, which the caller retries).
    s.execute(insert(User).values(address=address).on_conflict_do_nothing(index_elements=[User.address]))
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
