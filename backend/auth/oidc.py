"""Signs people in with any OpenID Connect provider: authorization code flow with PKCE."""

import base64
import hashlib
import secrets
from urllib.parse import quote, urlencode, urlsplit

import httpx
import jwt
from pydantic import BaseModel

from backend.auth.users import Role, User
from backend.config import Settings, is_local

#: Signatures made with a private key. A shared-secret algorithm would let anyone who knows the secret mint a token.
_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"]
_CLOCK_SKEW_SECONDS = 60


class SignInFailed(Exception):
    """The provider's answer cannot be trusted, or did not arrive."""


class NoRole(Exception):
    """The person is who they say, but has not been given access."""

    def __init__(self, user: User) -> None:
        super().__init__(user.label)
        self.user = user


class Attempt(BaseModel):
    """What must match when the person comes back from the provider. Kept in their own browser."""

    state: str
    nonce: str
    verifier: str
    next: str

    @classmethod
    def start(cls, next: str) -> "Attempt":
        return cls(
            state=secrets.token_urlsafe(32), nonce=secrets.token_urlsafe(32), verifier=secrets.token_urlsafe(48), next=next
        )


class IdentityProvider:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._issuer = settings.oidc_issuer.rstrip("/")
        self._http = httpx.AsyncClient(timeout=10, transport=transport)
        self._metadata: dict | None = None
        self._keys: list[jwt.PyJWK] = []

    async def close(self) -> None:
        await self._http.aclose()

    @property
    def redirect_uri(self) -> str:
        return f"{self._settings.public_url}/api/auth/callback"

    async def sign_in_url(self, attempt: Attempt) -> str:
        challenge = base64.urlsafe_b64encode(hashlib.sha256(attempt.verifier.encode()).digest()).rstrip(b"=").decode()
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self._settings.oidc_client_id,
                "redirect_uri": self.redirect_uri,
                "scope": self._settings.oidc_scopes,
                "state": attempt.state,
                "nonce": attempt.nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        endpoint = await self._endpoint("authorization_endpoint")
        return f"{endpoint}{'&' if '?' in endpoint else '?'}{query}"

    async def finish(self, code: str, attempt: Attempt) -> User:
        """Exchange the code, check the ID token, and work out the person's roles."""
        tokens = await self._exchange(code, attempt.verifier)
        claims = await self._verify(tokens.get("id_token"), attempt.nonce)
        if self._settings.oidc_groups_claim not in claims or "email" not in claims:
            # Some providers keep these out of the ID token.
            profile = await self._user_info(tokens.get("access_token"), claims["sub"])
            if "email" in claims:
                profile.pop("email_verified", None)  # It speaks for the profile's address, not for this one.
            claims = {**profile, **claims}
        user = self._user(claims)
        if not user.roles:
            raise NoRole(user)
        return user

    # --- Talking to the provider ---------------------------------------------------------------

    async def _json(self, method: str, url: str, **options) -> dict:
        try:
            response = await self._http.request(method, url, **options)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as error:
            # The address and status only: a token endpoint's reply can contain secrets.
            status = getattr(getattr(error, "response", None), "status_code", type(error).__name__)
            raise SignInFailed(f"{urlsplit(url).path} answered {status}") from error
        if not isinstance(body, dict):
            raise SignInFailed(f"{urlsplit(url).path} did not answer with an object")
        return body

    async def _discover(self) -> dict:
        if self._metadata is None:
            found = await self._json("GET", f"{self._issuer}/.well-known/openid-configuration")
            if str(found.get("issuer", "")).rstrip("/") != self._issuer:
                raise SignInFailed("the provider calls itself by another name than OIDC_ISSUER")
            self._metadata = found
        return self._metadata

    async def _endpoint(self, name: str) -> str:
        url = (await self._discover()).get(name)
        if not isinstance(url, str) or not (url.startswith("https://") or is_local(url)):
            raise SignInFailed(f"the provider has no secure {name}")
        return url

    async def _exchange(self, code: str, verifier: str) -> dict:
        settings = self._settings
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "client_id": settings.oidc_client_id,
            "code_verifier": verifier,
        }
        auth = None
        if settings.oidc_client_secret:
            secret = settings.oidc_client_secret.get_secret_value()
            methods = (await self._discover()).get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
            if "client_secret_basic" in methods:
                auth = httpx.BasicAuth(quote(settings.oidc_client_id, safe=""), quote(secret, safe=""))
            else:
                form["client_secret"] = secret
        options = {"auth": auth} if auth else {}
        return await self._json("POST", await self._endpoint("token_endpoint"), data=form, **options)

    async def _user_info(self, access_token: str | None, subject: str) -> dict:
        if not access_token or "userinfo_endpoint" not in await self._discover():
            return {}
        found = await self._json(
            "GET", await self._endpoint("userinfo_endpoint"), headers={"Authorization": f"Bearer {access_token}"}
        )
        if found.get("sub") != subject:
            raise SignInFailed("the profile belongs to someone else")
        return found

    # --- Checking what it said -----------------------------------------------------------------

    async def _verify(self, token: str | None, nonce: str) -> dict:
        if not token:
            raise SignInFailed("there is no ID token")
        client_id = self._settings.oidc_client_id
        try:
            claims = jwt.decode(
                token,
                await self._key(jwt.get_unverified_header(token).get("kid")),
                algorithms=_ALGORITHMS,
                audience=client_id,
                issuer=(await self._discover())["issuer"],
                leeway=_CLOCK_SKEW_SECONDS,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as error:
            raise SignInFailed(f"the ID token is not valid: {type(error).__name__}") from error
        if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
            raise SignInFailed("the ID token is for another sign-in")
        if claims.get("azp", client_id) != client_id:
            raise SignInFailed("the ID token was issued to another application")
        return claims

    async def _key(self, key_id: str | None) -> jwt.PyJWK:
        for attempt in range(2):
            if attempt or not self._keys:  # A key that is not known yet may be new, so look once more.
                found = await self._json("GET", await self._endpoint("jwks_uri"))
                self._keys = [key for key in jwt.PyJWKSet.from_dict(found).keys if key.public_key_use in (None, "sig")]
            for key in self._keys:
                if key.key_id == key_id or (key_id is None and len(self._keys) == 1):
                    return key
        raise SignInFailed("the ID token is signed with an unknown key")

    def _user(self, claims: dict) -> User:
        email = claims.get("email")
        email = email.strip().lower() if isinstance(email, str) and email.strip() else None
        # Anyone can type an address into some providers. Only one that was checked may grant a role.
        proven = email if claims.get("email_verified") in (True, "true") else None
        if claims.get("email_verified") in (False, "false"):
            email = None

        groups = claims.get(self._settings.oidc_groups_claim)
        groups = [groups] if isinstance(groups, str) else groups if isinstance(groups, list) else []
        roles = [
            role
            for role, members in self._settings.role_members.items()
            # An entry with an @ is a person, and anything else is a group.
            if any((entry.lower() == proven) if "@" in entry else (entry in groups) for entry in members)
        ]
        subject = str(claims["sub"])
        name = next((str(claims[key]).strip() for key in ("name", "preferred_username") if claims.get(key)), "")
        return User(
            provider=self._issuer, subject=subject, name=" ".join(name.split()) or email or subject, email=email,
            roles=[Role(role) for role in roles],
        )
