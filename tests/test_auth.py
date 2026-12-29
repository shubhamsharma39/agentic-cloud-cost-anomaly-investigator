"""Signing in, roles, and the ways around them that must not work."""

import base64
import hashlib
import json
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.api.auth import safe_path
from backend.auth.oidc import IdentityProvider
from backend.auth.users import User
from backend.config import Settings
from backend.main import create_app
from tests.conftest import empty_database

ISSUER = "https://login.example.com/tenant"
HOME = "https://ops.example.com"
KEY, OTHER_KEY = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))

#: What each role may call. A route missing here fails the test below, so a new one cannot be left open by accident.
ROUTES = {
    "view": [
        ("GET", "/api/overview"), ("GET", "/api/flow"), ("GET", "/api/transactions"),
        ("GET", "/api/transactions/{case_id}"), ("GET", "/api/transactions/{case_id}/brief"), ("GET", "/api/incidents"),
        ("GET", "/api/incidents/{incident_id}"), ("GET", "/api/pulse"), ("GET", "/api/evaluation"), ("GET", "/api/policy"),
        ("POST", "/api/simulate"), ("POST", "/api/copilot"),
    ],
    "decide": [
        ("POST", "/api/transactions/{case_id}/investigate"), ("POST", "/api/transactions/{case_id}/investigate/stream"),
        ("POST", "/api/transactions/{case_id}/reviews"),
    ],
    "manage": [
        ("POST", "/api/events"), ("POST", "/api/synthetic/dataset"), ("POST", "/api/import/preview"),
        ("POST", "/api/import"), ("POST", "/api/live"), ("POST", "/api/evaluation"),
    ],
    "audit": [("GET", "/api/audit"), ("GET", "/api/audit/export")],
}
MAY = {
    "viewer": {"view"}, "operator": {"view", "decide"}, "admin": {"view", "decide", "manage"}, "auditor": {"audit"},
}


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    with empty_database(tmp_path_factory.mktemp("auth")) as url:
        yield url


@pytest.fixture(scope="module")
def demo_app(database):
    settings = Settings(_env_file=None, database_url=database, demo_accounts=True)
    with TestClient(create_app(settings), base_url="http://localhost") as client:
        client.post("/api/auth/demo", json={"role": "admin"})
        client.post("/api/synthetic/dataset", json={"dataset": "batch"})
        yield client.app


def browser(app, base_url="http://localhost"):
    """A new browser with no cookies. The application is already running."""
    return TestClient(app, base_url=base_url, follow_redirects=False)


def demo(app, role):
    client = browser(app)
    assert client.post("/api/auth/demo", json={"role": role}).status_code == 200
    return client


# --- Roles ------------------------------------------------------------------------------------------


def test_every_route_is_covered(demo_app):
    paths = demo_app.openapi()["paths"]
    found = {(method.upper(), path) for path, methods in paths.items() for method in methods}
    public = {"/health", *(path for path in paths if path.startswith("/api/auth/"))}
    assert {route for route in found if route[1] not in public} == {route for routes in ROUTES.values() for route in routes}


def test_nothing_works_without_signing_in(demo_app):
    client = browser(demo_app)
    for method, path in (route for routes in ROUTES.values() for route in routes):
        assert client.request(method, path).status_code == 401, path
    client.cookies.set("session", "guess")
    assert client.get("/api/overview").status_code == 401
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("role", MAY)
def test_a_role_reaches_only_what_it_should(demo_app, role):
    client = demo(demo_app, role)
    assert set(client.get("/api/auth/me").json()["permissions"]) == MAY[role]
    for permission, routes in ROUTES.items():
        for method, path in routes:
            if permission in MAY[role]:
                if path != "/api/evaluation":  # A run with no body would start one.
                    assert client.request(method, path).status_code in (200, 404, 422), path
            else:
                assert client.request(method, path).status_code == 403, path


def test_a_decision_carries_the_verified_name(demo_app):
    operator, auditor = demo(demo_app, "operator"), demo(demo_app, "auditor")
    url = "/api/transactions/TXN-1001/reviews"
    assert operator.post(url, json={"decision": "ACKNOWLEDGED", "reviewer": "The CFO"}).status_code == 422
    assert operator.post(url, json={"decision": "ACKNOWLEDGED"}).json()["reviewer"] == "Demo operator (operator@demo.test)"
    operator.post("/api/transactions/TXN-1001/investigate")
    entries = auditor.get("/api/audit", params={"case_id": "TXN-1001"}).json()
    assert {entry["actor"] for entry in entries} == {"Demo operator (operator@demo.test)"}


def test_a_long_name_fits_the_audit_log():
    user = User(provider="p", subject="s", name="n" * 200, email="a@example.com", roles=[])
    assert len(user.label) == 80 and user.label.endswith("(a@example.com)")


# --- Sessions ---------------------------------------------------------------------------------------


def test_signing_out_ends_the_session_everywhere(demo_app):
    client = demo(demo_app, "viewer")
    stolen = client.cookies["session"]
    assert client.post("/api/auth/sign-out").status_code == 204
    copy = browser(demo_app)
    copy.cookies.set("session", stolen)
    assert copy.get("/api/overview").status_code == 401


def test_a_session_expires(demo_app):
    client = browser(demo_app)
    response = client.post("/api/auth/demo", json={"role": "viewer"})
    assert "HttpOnly" in response.headers["set-cookie"] and "samesite=lax" in response.headers["set-cookie"].lower()

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(hours=8, seconds=1)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("backend.auth.access.datetime", Later)
        assert client.get("/api/overview").status_code == 401
    assert client.get("/api/overview").status_code == 200


def test_another_site_cannot_act_for_someone(demo_app):
    client = demo(demo_app, "admin")
    for origin in ("https://evil.example", "null", "http://localhost:9999"):
        assert client.post("/api/live", json={}, headers={"Origin": origin}).status_code == 403
    assert client.post("/api/live", json={}, headers={"Origin": "http://localhost"}).status_code == 422


# --- Settings ---------------------------------------------------------------------------------------


def test_with_nothing_set_nobody_gets_in(database):
    with TestClient(create_app(Settings(_env_file=None, database_url=database)), base_url="http://localhost") as client:
        assert client.get("/api/auth/options").json() == {"sso": False, "demo": []}
        assert client.post("/api/auth/demo", json={"role": "admin"}).status_code == 404
        assert client.get("/api/auth/sign-in").status_code == 404
        assert client.get("/api/overview").status_code == 401


def test_test_accounts_work_only_on_this_machine(demo_app):
    assert browser(demo_app, "http://192.168.1.20:3000").post("/api/auth/demo", json={"role": "admin"}).status_code == 403
    forwarded = {"X-Forwarded-Host": "ops.example.com"}
    assert browser(demo_app).post("/api/auth/demo", json={"role": "admin"}, headers=forwarded).status_code == 403


SSO = {"oidc_issuer": ISSUER, "oidc_client_id": "ops", "public_url": HOME, "role_viewers": "payment-viewers"}


@pytest.mark.parametrize(
    "change",
    [
        {"demo_accounts": True},
        {"oidc_issuer": None, "demo_accounts": True},
        {"oidc_issuer": "http://login.example.com"},
        {"public_url": "http://ops.example.com"},
        {"oidc_client_id": ""},
        {"role_viewers": " , "},
    ],
    ids=["both kinds", "demo in public", "issuer without TLS", "site without TLS", "no client", "no roles"],
)
def test_unsafe_settings_stop_the_application(change):
    Settings(_env_file=None, **SSO)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **(SSO | change))


# --- Single sign-on ---------------------------------------------------------------------------------


class FakeProvider:
    """An identity provider that can be told to misbehave."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.claims, self.header, self.profile = {}, {"kid": "k1"}, None
        self.key, self.algorithm = KEY, "RS256"
        self.metadata, self.forms = {}, []
        self.sent = {}

    def answer(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/tenant")
        if path == "/.well-known/openid-configuration":
            return httpx.Response(200, json={
                "issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize", "token_endpoint": f"{ISSUER}/token",
                "jwks_uri": f"{ISSUER}/keys", "userinfo_endpoint": f"{ISSUER}/me", **self.metadata,
            })
        if path == "/keys":
            key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
            return httpx.Response(200, json={"keys": [{**key, "kid": "k1", "use": "sig", "alg": "RS256"}]})
        if path == "/me":
            return httpx.Response(200, json=self.profile or {"sub": "u1"})
        form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        self.forms.append((form, request.headers.get("authorization")))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        if form["code"] != "good" or challenge != self.sent["code_challenge"]:
            return httpx.Response(400, json={"error": "invalid_grant"})
        now = int(time.time())
        claims = {
            "iss": ISSUER, "aud": "ops", "sub": "u1", "iat": now, "exp": now + 300, "nonce": self.sent["nonce"],
            "name": "Asha Rao", "email": "asha@example.com", "groups": ["payment-operators"], **self.claims,
        }
        claims = {name: value for name, value in claims.items() if value is not None}
        return httpx.Response(200, json={
            "access_token": "at", "id_token": jwt.encode(claims, self.key, algorithm=self.algorithm, headers=self.header),
        })


@pytest.fixture(scope="module")
def sso(database):
    settings = Settings(
        _env_file=None, database_url=database, **SSO, oidc_client_secret="s3cret/+", role_operators="payment-operators",
        role_auditors="payment-auditors, lead@example.com",
    )
    provider = FakeProvider()
    with TestClient(create_app(settings), base_url=HOME) as client:
        client.app.state.identity_provider = IdentityProvider(settings, httpx.MockTransport(provider.answer))
        yield client.app, provider


@pytest.fixture
def provider(sso):
    sso[1].reset()
    return sso[1]


def go(sso, *, code="good", state=None, next="/transactions?view=attention"):
    """Sign in as a browser would, and return it with the last redirect."""
    app, provider = sso
    client = browser(app, HOME)
    location = client.get("/api/auth/sign-in", params={"next": next}).headers["location"]
    provider.sent = {name: values[0] for name, values in parse_qs(urlsplit(location).query).items()}
    response = client.get("/api/auth/callback", params={"code": code, "state": state or provider.sent["state"]})
    return client, response


def test_single_sign_on(sso, provider):
    client, response = go(sso)
    assert response.headers["location"] == "/transactions?view=attention"
    assert provider.sent["redirect_uri"] == f"{HOME}/api/auth/callback"
    assert provider.sent["code_challenge_method"] == "S256" and "s3cret" not in str(provider.sent)
    cookie = next(value for value in response.headers.get_list("set-cookie") if value.startswith("__Host-session="))
    assert "Secure" in cookie and "HttpOnly" in cookie and "Path=/" in cookie
    me = client.get("/api/auth/me").json()
    assert (me["name"], me["email"], me["roles"]) == ("Asha Rao", "asha@example.com", ["operator"])
    form, authorization = provider.forms[0]
    assert base64.b64decode(authorization.removeprefix("Basic ")) == b"ops:s3cret%2F%2B" and "client_secret" not in form


def test_the_secret_can_go_in_the_form(sso, provider):
    sso[0].state.identity_provider._metadata = None
    provider.metadata = {"token_endpoint_auth_methods_supported": ["client_secret_post"]}
    assert go(sso)[1].headers["location"].startswith("/transactions")
    assert provider.forms[0][0]["client_secret"] == "s3cret/+"
    sso[0].state.identity_provider._metadata = None


@pytest.mark.parametrize(
    ("claims", "roles"),
    [
        ({"groups": ["payment-operators", "payment-auditors", "other"]}, ["operator", "auditor"]),
        ({"groups": "payment-viewers"}, ["viewer"]),
        ({"groups": None, "email": "Lead@Example.com", "email_verified": True}, ["auditor"]),
    ],
    ids=["several groups", "one group as text", "a verified address"],
)
def test_roles_come_from_groups_and_verified_addresses(sso, provider, claims, roles):
    provider.claims = claims
    assert go(sso)[0].get("/api/auth/me").json()["roles"] == roles


@pytest.mark.parametrize(
    "claims",
    [
        {"groups": []},
        {"groups": ["Payment-Operators"]},
        {"groups": {"payment-operators": True}},
        {"groups": None, "email": "lead@example.com"},
        {"groups": None, "email": "lead@example.com", "email_verified": False},
        {"groups": ["lead@example.com"]},
    ],
    ids=["none", "another case", "not a list", "address not verified", "address refused", "address as a group"],
)
def test_someone_without_a_role_is_refused(sso, provider, claims):
    provider.claims = claims
    client, response = go(sso)
    assert response.headers["location"] == "/sign-in?problem=no-role"
    assert client.get("/api/auth/me").status_code == 401


def test_the_profile_fills_in_what_the_token_leaves_out(sso, provider):
    provider.claims = {"groups": None}
    provider.profile = {"sub": "u1", "groups": ["payment-viewers"]}
    assert go(sso)[0].get("/api/auth/me").json()["roles"] == ["viewer"]
    # The profile's verified address says nothing about a different one in the token.
    provider.claims = {"groups": None, "email": "lead@example.com"}
    provider.profile = {"sub": "u1", "email": "asha@example.com", "email_verified": True}
    assert go(sso)[1].headers["location"] == "/sign-in?problem=no-role"
    provider.profile = {"sub": "someone-else", "groups": ["payment-viewers"]}
    assert go(sso)[1].headers["location"] == "/sign-in?problem=refused"


@pytest.mark.parametrize(
    "change",
    [
        {"key": OTHER_KEY},
        {"key": OTHER_KEY, "header": {"kid": "unknown"}},
        {"key": "ops" * 20, "algorithm": "HS256"},
        {"key": None, "algorithm": "none"},
        {"claims": {"iss": "https://evil.example"}},
        {"claims": {"aud": "another-app"}},
        {"claims": {"azp": "another-app"}},
        {"claims": {"exp": int(time.time()) - 600}},
        {"claims": {"exp": None}},
        {"claims": {"nonce": "from another sign-in"}},
        {"claims": {"nonce": None}},
    ],
    ids=["forged", "unknown key", "shared secret", "unsigned", "issuer", "audience", "party", "expired", "endless", "replayed", "no nonce"],
)
def test_a_token_that_cannot_be_trusted_is_refused(sso, provider, change):
    for name, value in change.items():
        setattr(provider, name, value)
    client, response = go(sso)
    assert response.headers["location"] == "/sign-in?problem=refused"
    assert client.get("/api/auth/me").status_code == 401


def test_a_sign_in_must_finish_where_it_started(sso, provider):
    assert go(sso, state="guess")[1].headers["location"] == "/sign-in?problem=expired"
    assert go(sso, code="stolen")[1].headers["location"] == "/sign-in?problem=refused"
    stranger = browser(sso[0], HOME)
    link = stranger.get("/api/auth/callback", params={"code": "good", "state": provider.sent["state"]})
    assert link.headers["location"] == "/sign-in?problem=expired"


def test_the_provider_must_be_who_it_says(sso, provider):
    sso[0].state.identity_provider._metadata = None
    provider.metadata = {"issuer": "https://evil.example"}
    assert browser(sso[0], HOME).get("/api/auth/sign-in").headers["location"] == "/sign-in?problem=unavailable"


@pytest.mark.parametrize("path", ["https://evil.example", "//evil.example", "/\\evil.example", "/a\n/b", "/api/auth/sign-in", "", "a"])
def test_signing_in_never_leads_to_another_site(path):
    assert safe_path(path) == "/"
    assert safe_path("/transactions?q=1") == "/transactions?q=1"


def test_a_test_account_session_dies_when_sso_takes_over(demo_app, sso):
    token = demo(demo_app, "admin").cookies["session"]
    client = browser(sso[0], HOME)
    client.cookies.set("__Host-session", token, domain="ops.example.com")
    assert client.get("/api/overview").status_code == 401


def test_sign_ins_and_refusals_are_audited(sso, provider):
    provider.claims = {"groups": ["payment-auditors"]}
    client, _ = go(sso)
    provider.claims = {"groups": []}
    go(sso)
    for action in ("SIGNED_IN", "SIGN_IN_REFUSED"):
        entry = client.get("/api/audit", params={"action": action}).json()[0]
        assert entry["actor"] == "Asha Rao (asha@example.com)" and entry["detail"]["subject"] == "u1"
