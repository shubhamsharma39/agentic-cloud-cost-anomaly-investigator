"""Signing in and out. These are the only API routes that work without a session."""

import base64
import binascii
import logging
import secrets
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ValidationError

from backend.auth.access import CurrentUser, close_session, find_user, open_session
from backend.auth.oidc import Attempt, IdentityProvider, NoRole, SignInFailed
from backend.auth.users import DEMO_USERS, Role, User
from backend.config import Settings, is_local

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth")

_ATTEMPT_SECONDS = 600


class Options(BaseModel):
    """How a person can sign in here."""

    sso: bool
    demo: list[User]


class DemoRequest(BaseModel):
    role: Role


def _attempt_cookie(settings: Settings) -> str:
    return "__Host-sign-in" if settings.secure_cookies else "sign-in"


def safe_path(path: str) -> str:
    """Only a path on this site. Anything else could send the person elsewhere after they sign in."""
    ours = path.startswith("/") and not path.startswith(("//", "/api/", "/sign-in"))
    return path if ours and path.isprintable() and "\\" not in path else "/"


def _go(path: str) -> RedirectResponse:
    return RedirectResponse(path, 303, headers={"Cache-Control": "no-store"})


@router.get("/options")
async def options(request: Request) -> Options:
    settings: Settings = request.app.state.settings
    return Options(sso=settings.oidc_issuer is not None, demo=list(DEMO_USERS.values()) if settings.demo_accounts else [])


@router.get("/me")
async def me(user: CurrentUser) -> User:
    return user


@router.get("/sign-in")
async def sign_in(request: Request, next: Annotated[str, Query(max_length=1000)] = "/") -> Response:
    """Send the person to the identity provider."""
    provider: IdentityProvider | None = request.app.state.identity_provider
    if provider is None:
        raise HTTPException(404, "Single sign-on is not set up.")
    attempt = Attempt.start(safe_path(next))
    try:
        response = _go(await provider.sign_in_url(attempt))
    except SignInFailed as error:
        logger.warning("Sign-in could not start: %s", error)
        return _go("/sign-in?problem=unavailable")
    settings: Settings = request.app.state.settings
    response.set_cookie(
        _attempt_cookie(settings), base64.urlsafe_b64encode(attempt.model_dump_json().encode()).decode(),
        max_age=_ATTEMPT_SECONDS, path="/", httponly=True, samesite="lax", secure=settings.secure_cookies,
    )
    return response


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = "") -> Response:
    """The provider sends the person back here with a one-time code."""
    settings: Settings = request.app.state.settings
    response = await _finish(request, code, state)
    response.delete_cookie(
        _attempt_cookie(settings), path="/", httponly=True, samesite="lax", secure=settings.secure_cookies
    )
    return response


async def _finish(request: Request, code: str, state: str) -> RedirectResponse:
    provider: IdentityProvider | None = request.app.state.identity_provider
    settings: Settings = request.app.state.settings
    repository = request.app.state.operations.repository
    if provider is None:
        raise HTTPException(404, "Single sign-on is not set up.")
    try:
        attempt = Attempt.model_validate_json(base64.urlsafe_b64decode(request.cookies.get(_attempt_cookie(settings), "")))
    except (ValidationError, binascii.Error, ValueError):
        return _go("/sign-in?problem=expired")
    # The state proves that this browser started the sign-in, so nobody can be signed in as someone else by a link.
    if not secrets.compare_digest(state.encode(), attempt.state.encode()):
        return _go("/sign-in?problem=expired")
    if not code:
        return _go("/sign-in?problem=refused")
    try:
        user = await provider.finish(code, attempt)
    except NoRole as refused:
        detail = {"subject": refused.user.subject, "reason": "no role"}
        await repository.add_audit(refused.user.label, "SIGN_IN_REFUSED", detail)
        return _go("/sign-in?problem=no-role")
    except SignInFailed as error:
        logger.warning("Sign-in failed: %s", error)
        return _go("/sign-in?problem=refused")
    response = _go(safe_path(attempt.next))
    await close_session(request, response, settings, repository)
    await _welcome(request, response, user)
    return response


@router.post("/demo")
async def demo(body: DemoRequest, request: Request, response: Response) -> User:
    """Sign in as a test account. It works only on this machine, and never beside single sign-on."""
    settings: Settings = request.app.state.settings
    if not settings.demo_accounts:
        raise HTTPException(404, "Test accounts are switched off.")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    if not is_local(f"http://{host}"):
        raise HTTPException(403, "Test accounts work only on the computer that runs the application.")
    user = DEMO_USERS[body.role]
    await close_session(request, response, settings, request.app.state.operations.repository)
    await _welcome(request, response, user)
    return user


async def _welcome(request: Request, response: Response, user: User) -> None:
    repository = request.app.state.operations.repository
    await open_session(user, response, request.app.state.settings, repository)
    detail = {"subject": user.subject, "provider": user.provider, "roles": [role.value for role in user.roles]}
    await repository.add_audit(user.label, "SIGNED_IN", detail)


@router.post("/sign-out", status_code=204)
async def sign_out(request: Request, response: Response) -> None:
    repository = request.app.state.operations.repository
    user = await find_user(request)
    await close_session(request, response, request.app.state.settings, repository)
    if user:
        await repository.add_audit(user.label, "SIGNED_OUT", {"subject": user.subject})
