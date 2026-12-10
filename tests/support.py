from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy.orm import Session

from app import service
from app.db import Database
from app.models import SopStep, SopTemplate
from app.seed import (
    DEMO_ORG,
    DEMO_ORG_OTHER,
    DEMO_SITE_NORTH,
    DEMO_SITE_OTHER,
    DEMO_SITE_SOUTH,
    demo_user_id,
)

ROLE_CODES: tuple[str, ...] = (
    "ops_supervisor",
    "knowledge_admin",
    "event_specialist",
    "leasing_advisor",
    "space_steward",
    "front_desk",
    "auditor",
)

EDIT_ANY_ROLES = ("ops_supervisor", "knowledge_admin")

RELATIVE_DUE_RULE = {"type": "relative", "offset_minutes": 30}
ALWAYS_CONDITION = {"kind": "always"}


def _as_uuid(value: Any) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def step_spec(
    name: str = "步骤",
    exec_role: str = "ops_supervisor",
    due_rule: dict[str, Any] | None = None,
    condition: dict[str, Any] | None = None,
    depends_on: Sequence[uuid.UUID] = (),
    step_id: uuid.UUID | None = None,
    is_required: bool = True,
) -> dict[str, Any]:
    return {
        "id": str(step_id) if step_id is not None else None,
        "name": name,
        "exec_role": exec_role,
        "due_rule": dict(due_rule or RELATIVE_DUE_RULE),
        "condition": dict(condition or ALWAYS_CONDITION),
        "depends_on": [str(value) for value in depends_on],
        "is_required": is_required,
    }


def default_steps(count: int = 3) -> list[dict[str, Any]]:
    return [step_spec(name=f"步骤 {index}") for index in range(1, count + 1)]


def create_template_row(
    database: Database,
    *,
    owner_role: str = "ops_supervisor",
    status: str = "draft",
    stage: str = "会员到访接待",
    name: str = "会员到访接待标准作业",
    site_id: str = DEMO_SITE_NORTH,
    org_id: str = DEMO_ORG,
    steps: int | Sequence[dict[str, Any]] | None = None,
    archived: bool = False,
) -> uuid.UUID:
    """Insert a template (and its steps) straight through the ORM."""
    specs: list[dict[str, Any]] = (
        default_steps(steps) if isinstance(steps, int) else list(steps or [])
    )
    with database.session() as session:
        template = SopTemplate(
            org_id=org_id,
            site_id=site_id,
            name=name,
            stage=stage,
            status="draft",
            owner_role=owner_role,
            version=1,
            created_by=str(demo_user_id("ops_supervisor")),
        )
        session.add(template)
        session.flush()
        for index, spec in enumerate(specs, start=1):
            session.add(
                SopStep(
                    id=_as_uuid(spec["id"]) if spec.get("id") else uuid.uuid4(),
                    org_id=template.org_id,
                    site_id=template.site_id,
                    template_id=template.id,
                    seq=index,
                    name=spec["name"],
                    exec_role=spec["exec_role"],
                    due_rule=spec["due_rule"],
                    condition_expr=spec["condition"],
                    depends_on=[str(value) for value in spec.get("depends_on") or []],
                    is_required=spec.get("is_required", True),
                    created_by=str(demo_user_id("ops_supervisor")),
                )
            )
        session.flush()
        if status == "published":
            service.publish_template(session, template)
        elif status == "archived":
            template.status = "archived"
        session.commit()
        return template.id


def step_ids(database: Database, template_id: uuid.UUID) -> list[uuid.UUID]:
    with database.session() as session:
        rows = service.load_steps(session, template_id)
        return [row.id for row in rows]


def step_seqs(database: Database, template_id: uuid.UUID) -> list[int]:
    with database.session() as session:
        rows = service.load_steps(session, template_id)
        return [row.seq for row in rows]


def raw_step_rows(database: Database, template_id: uuid.UUID) -> list[dict[str, Any]]:
    with database.session() as session:
        rows = service.load_steps(session, template_id)
        return [
            {
                "id": row.id,
                "seq": row.seq,
                "name": row.name,
                "exec_role": row.exec_role,
                "depends_on": [str(item) for item in (row.depends_on or [])],
                "deleted_at": row.deleted_at,
            }
            for row in rows
        ]


def template_row(database: Database, template_id: uuid.UUID) -> dict[str, Any] | None:
    with database.session() as session:
        row = session.get(SopTemplate, template_id)
        if row is None:
            return None
        return {
            "id": row.id,
            "status": row.status,
            "version": row.version,
            "deleted_at": row.deleted_at,
            "site_id": row.site_id,
            "org_id": row.org_id,
            "owner_role": row.owner_role,
            "source_template_id": row.source_template_id,
        }


def all_keys(mapping: dict[str, Any]) -> Iterable[str]:
    return mapping.keys()

