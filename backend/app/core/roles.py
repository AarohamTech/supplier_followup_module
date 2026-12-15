"""Role definitions and hierarchy — the single source of truth for RBAC.

Four roles, ranked. Each higher role implicitly includes the powers of the
lower ones via `role_at_least()`:

    admin  (4) → everything, including user management
    manager(3) → approve/send mail, escalate, edit settings/automation
    user   (2) → operational work: drafts, tasks, triage, record edits
    account(2) → same rank and access as user (a separate label for the
                 accounts team)
    viewer (1) → read-only

This module has no framework dependencies so it can be imported anywhere
(models, services, routers, tests) without cycles.
"""
from __future__ import annotations


class Role:
    ADMIN = "admin"
    MANAGER = "manager"
    USER = "user"
    # Accounts team. Same rank as USER, so every `role_at_least` guard treats
    # it exactly like a user — no extra or fewer permissions.
    ACCOUNT = "account"
    VIEWER = "viewer"
    # External supplier portal account. Deliberately OUTSIDE the staff ladder
    # (rank 0) so it never satisfies any staff guard; account type is decided by
    # User.supplier_id, this string just labels the row. See core/deps.py.
    SUPPLIER = "supplier"
    # Internal employee portal account (purchase desk owner). Also OUTSIDE the
    # staff ladder (rank 0) — account type is decided by User.emp_code; this
    # string just labels the row. Scoped to their own POs. See core/deps.py.
    EMPLOYEE = "employee"


# Ordered low → high. Order matters for UI dropdowns and ranking. This is the
# *staff* ladder only — `supplier`/`employee` are intentionally excluded so admin
# user dropdowns and `require_role` comparisons stay unchanged.
ALL_ROLES: tuple[str, ...] = (Role.VIEWER, Role.USER, Role.ACCOUNT, Role.MANAGER, Role.ADMIN)

# Every role string the system recognises (staff ladder + portal account labels).
KNOWN_ROLES: tuple[str, ...] = ALL_ROLES + (Role.SUPPLIER, Role.EMPLOYEE)

DEFAULT_ROLE = Role.VIEWER

# Staff roles rank 1..4 (account shares user's rank); supplier/employee rank 0
# (below viewer) so role_at_least never admits a portal account to a staff-gated
# endpoint.
_RANK: dict[str, int] = {
    Role.VIEWER: 1,
    Role.USER: 2,
    Role.ACCOUNT: 2,
    Role.MANAGER: 3,
    Role.ADMIN: 4,
}
_RANK[Role.SUPPLIER] = 0
_RANK[Role.EMPLOYEE] = 0


def is_valid_role(role: str | None) -> bool:
    return role in KNOWN_ROLES


def normalize_role(role: str | None) -> str:
    """Coerce arbitrary input to a known role, defaulting to the lowest staff role.

    Known roles (incl. `supplier`) round-trip unchanged; anything unrecognised
    falls back to the default so a typo can never silently grant access.
    """
    if role is None:
        return DEFAULT_ROLE
    candidate = role.strip().lower()
    return candidate if candidate in KNOWN_ROLES else DEFAULT_ROLE


def rank(role: str | None) -> int:
    return _RANK.get(normalize_role(role), 0)


def role_at_least(role: str | None, minimum: str) -> bool:
    """True if `role` is `minimum` or more privileged."""
    return rank(role) >= rank(minimum)
