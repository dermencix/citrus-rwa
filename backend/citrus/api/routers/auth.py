from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status

from citrus.api import schemas
from citrus.api.deps import SESSION_COOKIE, CurrentUser, Db, SettingsDep, roles_of
from citrus.auth.sessions import consume_nonce, create_session, end_session, issue_nonce, utcnow
from citrus.auth.siwe import SiweError, verify_signed_message

router = APIRouter(prefix="/auth", tags=["auth"])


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
    # Checked after the signature so a forged message cannot burn someone else's nonce.
    if not consume_nonce(db, msg.nonce):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid sign-in: unknown or expired nonce")

    address = msg.address.lower()
    token = create_session(db, address, settings.session_ttl_seconds)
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
