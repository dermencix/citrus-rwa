from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status
from sqlalchemy.exc import DBAPIError

from citrus.api import schemas
from citrus.api.deps import SESSION_COOKIE, CurrentUser, Db, SettingsDep, begin_snapshot, roles_of
from citrus.auth.sessions import (
    consume_nonce,
    create_session,
    end_session,
    is_serialization_failure,
    issue_nonce,
    utcnow,
)
from citrus.auth.siwe import SiweError, verify_signed_message

router = APIRouter(prefix="/auth", tags=["auth"])

SIGN_IN_ATTEMPTS = 3  # serialization failures are retried on a fresh snapshot


def _me(db: Db, address: str) -> schemas.MeOut:
    return schemas.MeOut(
        address=address,
        roles=[schemas.RoleOut(contract=r.contract, role=r.role_name) for r in roles_of(db, address)],
    )


@router.get("/nonce")
def get_nonce(db: Db, settings: SettingsDep) -> schemas.NonceOut:
    nonce = issue_nonce(db, settings.nonce_ttl_seconds)
    return schemas.NonceOut(
        nonce=nonce.nonce,
        expires_at=nonce.expires_at,
        domain=settings.siwe_domain,
        uri=settings.siwe_uri,
        chain_id=settings.chain_id,
    )


def _use_nonce(db: Db, nonce: str, address: str, ttl_seconds: int) -> str | None:
    """Consumes the nonce and opens a session; None if the nonce is unknown, used or expired.

    Two requests with the same nonce overlap under REPEATABLE READ: the second one's DELETE fails
    with a serialization failure once the first commits. Nothing else has been written by then, so
    the attempt is rolled back and repeated on a fresh snapshot, where the nonce is simply gone.
    """
    for attempt in range(1, SIGN_IN_ATTEMPTS + 1):
        try:
            if not consume_nonce(db, nonce):
                return None
            return create_session(db, address, ttl_seconds)
        except DBAPIError as exc:
            if not is_serialization_failure(exc):
                raise
            db.rollback()
            if attempt == SIGN_IN_ATTEMPTS:
                raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "sign-in busy, try again") from exc
            begin_snapshot(db)
    raise AssertionError("unreachable")


@router.post("/verify")
def verify(body: schemas.SignInIn, response: Response, db: Db, settings: SettingsDep) -> schemas.MeOut:
    try:
        msg = verify_signed_message(
            body.message,
            body.signature,
            domain=settings.siwe_domain,
            uri=settings.siwe_uri,
            chain_id=settings.chain_id,
            now=utcnow(),
        )
    except SiweError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"invalid sign-in: {exc}") from exc
    address = msg.address.lower()
    # Checked after the signature so a forged message cannot burn someone else's nonce.
    token = _use_nonce(db, msg.nonce, address, settings.session_ttl_seconds)
    if token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid sign-in: unknown or expired nonce")
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return _me(db, address)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response, db: Db, token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None
) -> None:
    if token:
        end_session(db, token)
    response.delete_cookie(SESSION_COOKIE)


@router.get("/me")
def me(db: Db, user: CurrentUser) -> schemas.MeOut:
    return _me(db, user)
