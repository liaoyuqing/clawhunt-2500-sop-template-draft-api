from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import IamUser, RoleDictionary

ROLE_ROWS: tuple[tuple[str, str, bool, int], ...] = (
    ("ops_supervisor", "运营主管", True, 10),
    ("knowledge_admin", "知识管理员", True, 20),
    ("event_specialist", "会务专员", True, 30),
    ("leasing_advisor", "招商顾问", True, 40),
    ("space_steward", "空间管家", True, 50),
    ("front_desk", "前台", False, 60),
    ("auditor", "审计员", False, 70),
)

EDIT_ANY_ROLES = frozenset({"ops_supervisor", "knowledge_admin"})
ALL_SITE_SCOPE_ROLES = frozenset({"ops_supervisor", "knowledge_admin", "auditor"})

DEMO_ORG = "org-demo-alpha"
DEMO_ORG_OTHER = "org-demo-beta"
DEMO_SITE_NORTH = "site-demo-north"
DEMO_SITE_SOUTH = "site-demo-south"
DEMO_SITE_OTHER = "site-demo-remote"

_NAMESPACE = uuid.UUID("6f1b1f3c-1d2a-4a9e-9d55-1c2b3a4d5e6f")


def demo_user_id(key: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, "demo-user:" + key)


DEMO_USERS: tuple[tuple[str, str, str, str], ...] = (
    ("ops_supervisor", DEMO_ORG, DEMO_SITE_NORTH, "示范账号·运营主管"),
    ("knowledge_admin", DEMO_ORG, DEMO_SITE_NORTH, "示范账号·知识管理员"),
    ("event_specialist", DEMO_ORG, DEMO_SITE_NORTH, "示范账号·会务专员"),
    ("leasing_advisor", DEMO_ORG, DEMO_SITE_NORTH, "示范账号·招商顾问"),
    ("space_steward", DEMO_ORG, DEMO_SITE_NORTH, "示范账号·空间管家"),
    ("front_desk", DEMO_ORG, DEMO_SITE_NORTH, "示范账号·前台"),
    ("auditor", DEMO_ORG, DEMO_SITE_NORTH, "示范账号·审计员"),
    ("ops_supervisor@south", DEMO_ORG, DEMO_SITE_SOUTH, "示范账号·运营主管（南馆）"),
    ("front_desk@south", DEMO_ORG, DEMO_SITE_SOUTH, "示范账号·前台（南馆）"),
    ("ops_supervisor@other", DEMO_ORG_OTHER, DEMO_SITE_OTHER, "示范账号·运营主管（兄弟组织）"),
)


def users_by_key() -> dict[str, uuid.UUID]:
    """Map a stable demo key (role code or role@site suffix) to its user id."""
    mapping: dict[str, uuid.UUID] = {}
    for key, _org, _site, _name in DEMO_USERS:
        mapping[key] = demo_user_id(key)
    return mapping


def seed_reference_data(session: Session) -> None:
    """Insert the role dictionary and the fictional demo identities (idempotent)."""
    existing_roles = set(session.scalars(select(RoleDictionary.code)).all())
    if not existing_roles:
        for code, name, can_edit, order in ROLE_ROWS:
            session.add(
                RoleDictionary(
                    code=code, name=name, can_edit_sop=can_edit, is_active=True, sort_order=order
                )
            )
    existing_users = set(session.scalars(select(IamUser.id)).all())
    if not existing_users:
        for key, org_id, site_id, name in DEMO_USERS:
        
            role_code = key.split("@", 1)[0]
            session.add(
                IamUser(
                    id=demo_user_id(key),
                    org_id=org_id,
                    site_id=site_id,
                    role_code=role_code,
                    display_name=name,
                )
            )
    session.commit()

