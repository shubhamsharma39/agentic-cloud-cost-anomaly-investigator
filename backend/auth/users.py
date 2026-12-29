"""Who is signed in, and what each role may do."""

from enum import StrEnum

from pydantic import BaseModel, computed_field

#: The width of the audit log's actor column.
_LABEL_LENGTH = 80


class Role(StrEnum):
    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"
    AUDITOR = "auditor"


class Permission(StrEnum):
    #: See payments, incidents and results, and ask the copilot about them.
    VIEW = "view"
    #: Run investigations and record decisions.
    DECIDE = "decide"
    #: Bring in or replace data, play scenarios and run evaluations.
    MANAGE = "manage"
    #: Read and export the audit log.
    AUDIT = "audit"


#: An admin cannot read the audit log, so nobody oversees their own work. A person can hold several roles.
GRANTS: dict[Role, frozenset[Permission]] = {
    Role.VIEWER: frozenset({Permission.VIEW}),
    Role.OPERATOR: frozenset({Permission.VIEW, Permission.DECIDE}),
    Role.ADMIN: frozenset({Permission.VIEW, Permission.DECIDE, Permission.MANAGE}),
    Role.AUDITOR: frozenset({Permission.AUDIT}),
}


class User(BaseModel):
    """A person, as their identity provider described them when they signed in."""

    #: The issuer that vouched for them, or "demo".
    provider: str
    #: The provider's own ID for the person. Names and addresses can change, and this does not.
    subject: str
    name: str
    email: str | None = None
    roles: list[Role]

    @computed_field
    @property
    def permissions(self) -> list[Permission]:
        held = frozenset().union(*(GRANTS[role] for role in self.roles))
        return [permission for permission in Permission if permission in held]

    @property
    def label(self) -> str:
        """How the audit log names them."""
        if not self.email:
            return self.name[:_LABEL_LENGTH]
        room = _LABEL_LENGTH - len(self.email) - 3
        return f"{self.name[:room]} ({self.email})" if room > 0 else self.email[:_LABEL_LENGTH]


DEMO = "demo"
DEMO_USERS = {
    role: User(provider=DEMO, subject=f"demo-{role}", name=f"Demo {role}", email=f"{role}@demo.test", roles=[role])
    for role in Role
}
