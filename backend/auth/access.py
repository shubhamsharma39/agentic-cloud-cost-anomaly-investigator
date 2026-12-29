"""Sessions, and the check that guards every route."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response

from backend.auth.users import DEMO, Permission, User
from backend.config import Settings
from backend.services.repository import Repository


def session_cookie(settings: Settings) -> str:
    # The __Host- prefix makes the browser refuse a cookie set by another subdomain or without HTTPS.
    return "__Host-session" if settings.secure_cookies else "session"


def _digest(token: str) -> str:
    """Only this is stored, so a copy of the database cannot be used to sign in."""
    return hashlib.sha256(token.encode()).hexdigest()


async def open_session(user: User, response: Response, settings: Settings, repository: Repository) -> None:
    token = secrets.token_urlsafe(32)
    life = timedelta(hours=settings.session_hours)
    await repository.add_session(_digest(token), user, expires_at=datetime.now(UTC) + life)
    response.set_cookie(
        session_cookie(settings), token, max_age=int(life.total_seconds()), path="/",
        httponly=True, samesite="lax", secure=settings.secure_cookies,
    )


async def close_session(request: Request, response: Response, settings: Settings, repository: Repository) -> None:
    if token := request.cookies.get(session_cookie(settings)):
        await repository.delete_session(_digest(token))
    response.delete_cookie(
        session_cookie(settings), path="/", httponly=True, samesite="lax", secure=settings.secure_cookies
    )


async def find_user(request: Request) -> User | None:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(session_cookie(settings))
    if not token:
        return None
    user = await request.app.state.operations.repository.get_session(_digest(token), now=datetime.now(UTC))
    # A session ends when the way it was opened is switched off.
    trusted = DEMO if settings.demo_accounts else (settings.oidc_issuer or "").rstrip("/")
    return user if user and trusted and user.provider == trusted else None


async def signed_in(request: Request) -> User:
    user = await find_user(request)
    if user is None:
        raise HTTPException(401, "Sign in to continue.")
    return user


CurrentUser = Annotated[User, Depends(signed_in)]


def requires(permission: Permission):
    async def check(user: CurrentUser) -> User:
        if permission not in user.permissions:
            raise HTTPException(403, "Your role does not allow this.")
        return user

    return Depends(check)
