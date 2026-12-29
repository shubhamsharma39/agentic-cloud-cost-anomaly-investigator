"""Application settings, read from the environment or a local .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent

WorkflowEngine = Literal["langgraph", "pydantic_ai"]



def is_local(url: str) -> bool:
    """Whether an address points at this machine."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # Storage. Without a DATABASE_URL the app uses a local SQLite file so it runs with no setup.
    database_url: str = f"sqlite+aiosqlite:///{(PROJECT_ROOT / 'payment_ops.db').as_posix()}"
    # Without a REDIS_URL, locks and cached values live in this process only.
    redis_url: str | None = None

    # Signing in. With neither of these set, nobody can get in.
    # Any OpenID Connect provider, named by its issuer address.
    oidc_issuer: str | None = None
    oidc_client_id: str = ""
    oidc_client_secret: SecretStr | None = None
    oidc_scopes: str = "openid profile email"
    oidc_groups_claim: str = "groups"
    # Who holds each role: group names, or verified email addresses, separated by commas.
    role_viewers: str = ""
    role_operators: str = ""
    role_admins: str = ""
    role_auditors: str = ""
    # One test account per role, with no password. For a demo on one machine.
    demo_accounts: bool = False
    # Where people open the dashboard. The provider sends them back here.
    public_url: str = "http://localhost:3000"
    session_hours: float = Field(default=8, gt=0, le=24)

    # What runs the investigation. Both run the same agents, in the same order, under the same safety engine.
    workflow_engine: WorkflowEngine = "langgraph"

    # LLM. Without a key, agents use their rule-based reasoning.
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.1-flash-lite"
    llm_timeout_seconds: float = Field(default=20.0, gt=0)
    # A call that has said nothing for this long has usually stalled, so it is dropped and sent again.
    llm_attempt_seconds: float = Field(default=6.0, gt=0)

    policy_path: Path = PROJECT_ROOT / "data" / "policies" / "recovery_policy.json"

    # Load the synthetic dataset on startup when the event table is empty.
    auto_seed: bool = True
    synthetic_seed: int = 42

    # Optional integrations. Each stays off until its address is set.
    kafka_bootstrap_servers: str | None = None
    kafka_topic: str = "payment-events"
    kafka_group_id: str = "agentic-cloud-cost-anomaly-investigator"
    otel_exporter_otlp_endpoint: str | None = None

    @field_validator("oidc_issuer", "oidc_client_secret", "redis_url", "gemini_api_key", "kafka_bootstrap_servers", "otel_exporter_otlp_endpoint", mode="before")
    @classmethod
    def blank_is_unset(cls, value: object) -> object:
        """Treat `KEY=` in a .env file the same as leaving the key out."""
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def refuse_unsafe_sign_in(self) -> "Settings":
        self.public_url = self.public_url.rstrip("/")
        if self.demo_accounts and self.oidc_issuer:
            raise ValueError("DEMO_ACCOUNTS would let anyone in without OIDC_ISSUER. Turn one of them off.")
        if self.demo_accounts and not is_local(self.public_url):
            raise ValueError("DEMO_ACCOUNTS works only while PUBLIC_URL is on localhost.")
        if self.oidc_issuer:
            for name, url in (("OIDC_ISSUER", self.oidc_issuer), ("PUBLIC_URL", self.public_url)):
                if not (url.startswith("https://") or is_local(url)):
                    raise ValueError(f"{name} must start with https://")
            if not self.oidc_client_id:
                raise ValueError("OIDC_ISSUER needs OIDC_CLIENT_ID.")
            if not any(self.role_members.values()):
                raise ValueError("Nobody holds a role. Set ROLE_VIEWERS, ROLE_OPERATORS, ROLE_ADMINS or ROLE_AUDITORS.")
        return self

    @property
    def role_members(self) -> dict[str, list[str]]:
        """Group names and email addresses, by role."""
        lists = {
            "viewer": self.role_viewers, "operator": self.role_operators,
            "admin": self.role_admins, "auditor": self.role_auditors,
        }
        return {role: [entry.strip() for entry in text.split(",") if entry.strip()] for role, text in lists.items()}

    @property
    def secure_cookies(self) -> bool:
        return self.public_url.startswith("https://")

    @field_validator("database_url")
    @classmethod
    def use_async_driver(cls, value: str) -> str:
        """Accept the plain postgresql:// form and select the async driver."""
        for prefix in ("postgresql://", "postgres://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value.removeprefix(prefix)
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
