from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError, conflict, forbidden, invalid, not_found
from app.models import IamUser, RoleDictionary, SopStep, SopTemplate, utcnow
from app.schemas import (
    ReorderRequest,
    StepIn,
    StepOut,
    StepPatch,
    TemplateCreate,
    TemplateDetail,
    TemplateOut,
    TemplatePage,
    TemplatePatch,
)
from app.seed import ALL_SITE_SCOPE_ROLES, EDIT_ANY_ROLES
from app.validation import StepDraft, TemplateDraft, raise_if_invalid, validate_draft

STATUS_DRAFT = "draft"
STATUS_PUBLISHED = "published"
STATUS_ARCHIVED = "archived"
TEMPLATE_STATUSES = (STATUS_DRAFT, STATUS_PUBLISHED, STATUS_ARCHIVED)

SEQ_OFFSET = 1000
TEMP_BASE = 100000


def load_roles(session: Session) -> dict[str, RoleDictionary]:
    return {row.code: row for row in session.scalars(select(RoleDictionary)).all()}


def load_steps(session: Session, template_id: uuid.UUID) -> list[SopStep]:
    stmt = (
        select(SopStep)
        .where(SopStep.template_id == template_id, SopStep.deleted_at.is_(None))
        .order_by(SopStep.seq)
    )
    return list(session.scalars(stmt).all())


def _scope(stmt: Any, user: IamUser) -> Any:
    stmt = stmt.where(SopTemplate.org_id == user.org_id)
    if user.role_code not in ALL_SITE_SCOPE_ROLES:
        stmt = stmt.where(SopTemplate.site_id == user.site_id)
    return stmt


def get_template(session: Session, user: IamUser, template_id: uuid.UUID) -> SopTemplate:
    stmt = _scope(
        select(SopTemplate).where(
            SopTemplate.id == template_id, SopTemplate.deleted_at.is_(None)
        ),
        user,
    )
    template = session.scalars(stmt).first()
    if template is None:
        raise not_found()
    return template


def ensure_can_edit(
    template: SopTemplate, user: IamUser, roles: dict[str, RoleDictionary]
) -> None:
    if user.role_code in EDIT_ANY_ROLES:
        return
    role = roles.get(user.role_code)
    if role is not None and role.is_active and role.can_edit_sop and template.owner_role == user.role_code:
        return
    raise forbidden(
        "role is not allowed to edit this SOP template draft",
        role=user.role_code,
        owner_role=template.owner_role,
        always_allowed=sorted(EDIT_ANY_ROLES),
    )


def ensure_can_create(user: IamUser, owner_role: str, roles: dict[str, RoleDictionary]) -> None:
    if user.role_code in EDIT_ANY_ROLES:
        return
    role = roles.get(user.role_code)
    if role is not None and role.is_active and role.can_edit_sop and owner_role == user.role_code:
        return
    raise forbidden(
        "role is not allowed to create SOP template drafts",
        role=user.role_code,
        owner_role=owner_role,
        always_allowed=sorted(EDIT_ANY_ROLES),
    )


def ensure_draft(template: SopTemplate) -> None:
    if template.status != STATUS_DRAFT:
        raise conflict(
            "TEMPLATE_NOT_DRAFT",
            "only draft templates can be modified",
            status=template.status,
            allowed_status=[STATUS_DRAFT],
        )


def _writable(
    session: Session, user: IamUser, template_id: uuid.UUID, roles: dict[str, RoleDictionary]
) -> SopTemplate:
    template = get_template(session, user, template_id)
    ensure_can_edit(template, user, roles)
    ensure_draft(template)
    return template


def _step_drafts(steps: Iterable[SopStep]) -> list[StepDraft]:
    drafts: list[StepDraft] = []
    for row in steps:
        drafts.append(
            StepDraft(
                id=row.id,
                seq=row.seq,
                name=row.name,
                exec_role=row.exec_role,
                due_rule=dict(row.due_rule or {}),
                condition=dict(row.condition_expr or {}),
                depends_on=[uuid.UUID(str(item)) for item in (row.depends_on or [])],
                is_required=row.is_required,
            )
        )
    return drafts


def _template_draft(template: SopTemplate, steps: Sequence[SopStep]) -> TemplateDraft:
    return TemplateDraft(
        name=template.name,
        stage=template.stage,
        owner_role=template.owner_role,
        steps=_step_drafts(steps),
    )


def _validate(template: SopTemplate, steps: Sequence[SopStep], roles: dict[str, RoleDictionary]) -> None:
    raise_if_invalid(validate_draft(_template_draft(template, steps), roles))


def _json_dump(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json")


def _new_step_row(
    template: SopTemplate, user: IamUser, item: StepIn, seq: int
) -> SopStep:
    return SopStep(
        id=item.id or uuid.uuid4(),
        org_id=template.org_id,
        site_id=template.site_id,
        template_id=template.id,
        seq=seq,
        name=item.name,
        exec_role=item.exec_role,
        due_rule=_json_dump(item.due_rule),
        condition_expr=_json_dump(item.condition),
        depends_on=[str(value) for value in item.depends_on],
        is_required=item.is_required,
        created_by=str(user.id),
    )


def _write_step_order(session: Session, rows: Sequence[SopStep]) -> None:
    """Resequence rows to 1..N without tripping the partial unique index.

    All active rows are parked in a disjoint temporary range first, so swapping
    two seq values never collides midway through the flush.
    """
    for index, row in enumerate(rows, start=1):
        row.seq = TEMP_BASE + index
    session.flush()
    for index, row in enumerate(rows, start=1):
        row.seq = index
    session.flush()


def _apply_steps(
    session: Session,
    template: SopTemplate,
    user: IamUser,
    items: Sequence[StepIn],
    roles: dict[str, RoleDictionary],
) -> None:
    existing = {row.id: row for row in load_steps(session, template.id)}
    keep: list[SopStep] = []
    created: list[SopStep] = []
    drafts: list[StepDraft] = []
    used: set[uuid.UUID] = set()

    for index, item in enumerate(items, start=1):
        step_id = item.id or uuid.uuid4()
        row = existing.get(step_id)
        if row is None:
            row = _new_step_row(template, user, item, seq=SEQ_OFFSET + len(created) + 1)
            row.id = step_id
            session.add(row)
            created.append(row)
        used.add(step_id)
        keep.append(row)
        drafts.append(
            StepDraft(
                id=step_id,
                seq=index,
                name=item.name,
                exec_role=item.exec_role,
                due_rule=_json_dump(item.due_rule),
                condition=_json_dump(item.condition),
                depends_on=list(item.depends_on),
                is_required=item.is_required,
            )
        )

    propose = TemplateDraft(
        name=template.name, stage=template.stage, owner_role=template.owner_role, steps=drafts
    )
    raise_if_invalid(validate_draft(propose, roles))

    for step_id, row in existing.items():
        if step_id not in used:
            row.deleted_at = utcnow()
            row.depends_on = []
            row.seq = row.seq + SEQ_OFFSET
    session.flush()

    for index, item in enumerate(items):
        row = keep[index]
        row.name = item.name
        row.exec_role = item.exec_role
        row.due_rule = _json_dump(item.due_rule)
        row.condition_expr = _json_dump(item.condition)
        row.depends_on = [str(value) for value in item.depends_on]
        row.is_required = item.is_required
    _write_step_order(session, keep)


def create_template(session: Session, user: IamUser, payload: TemplateCreate) -> TemplateDetail:
    roles = load_roles(session)
    ensure_can_create(user, payload.owner_role, roles)
    site_id = payload.site_id or user.site_id
    if user.role_code not in ALL_SITE_SCOPE_ROLES and site_id != user.site_id:
        raise forbidden("cannot create a template for another site", site_id=site_id)

    template = SopTemplate(
        org_id=user.org_id,
        site_id=site_id,
        name=payload.name,
        stage=payload.stage,
        status=STATUS_DRAFT,
        owner_role=payload.owner_role,
        version=1,
        description=payload.description,
        created_by=str(user.id),
    )
    session.add(template)
    session.flush()

    _apply_steps(session, template, user, payload.steps, roles)
    session.flush()
    session.refresh(template)
    return to_detail(session, template)


def list_templates(
    session: Session,
    user: IamUser,
    status: str | None,
    site_id: str | None,
    exec_role: str | None,
    owner_role: str | None,
    page: int,
    page_size: int,
) -> TemplatePage:
    stmt = select(SopTemplate).where(SopTemplate.deleted_at.is_(None))
    stmt = _scope(stmt, user)
    if status is not None:
        stmt = stmt.where(SopTemplate.status == status)
    if site_id is not None:
        stmt = stmt.where(SopTemplate.site_id == site_id)
    if owner_role is not None:
        stmt = stmt.where(SopTemplate.owner_role == owner_role)
    if exec_role is not None:
        sub = select(SopStep.template_id).where(
            SopStep.exec_role == exec_role, SopStep.deleted_at.is_(None)
        )
        stmt = stmt.where(SopTemplate.id.in_(sub))

    total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = session.scalars(
        stmt.order_by(SopTemplate.created_at.desc(), SopTemplate.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return TemplatePage(
        items=[TemplateOut.model_validate(row) for row in rows],
        total=int(total),
        page=page,
        page_size=page_size,
    )


def to_step_out(row: SopStep) -> StepOut:
    return StepOut(
        id=row.id,
        seq=row.seq,
        name=row.name,
        exec_role=row.exec_role,
        due_rule=dict(row.due_rule or {}),
        condition=dict(row.condition_expr or {}),
        depends_on=[uuid.UUID(str(item)) for item in (row.depends_on or [])],
        is_required=row.is_required,
    )


def to_detail(session: Session, template: SopTemplate) -> TemplateDetail:
    steps = load_steps(session, template.id)
    base = TemplateOut.model_validate(template)
    return TemplateDetail(**base.model_dump(), steps=[to_step_out(row) for row in steps])


def get_detail(session: Session, user: IamUser, template_id: uuid.UUID) -> TemplateDetail:
    template = get_template(session, user, template_id)
    return to_detail(session, template)


def patch_template(
    session: Session, user: IamUser, template_id: uuid.UUID, payload: TemplatePatch
) -> TemplateDetail:
    roles = load_roles(session)
    template = _writable(session, user, template_id, roles)

    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"] is not None:
        template.name = data["name"]
    if "stage" in data and data["stage"] is not None:
        template.stage = data["stage"]
    if "owner_role" in data and data["owner_role"] is not None:
        template.owner_role = data["owner_role"]
    if "description" in data:
        template.description = data["description"]
    template.updated_at = utcnow()
    session.flush()

    if payload.steps is not None:
        _apply_steps(session, template, user, payload.steps, roles)
    else:
        _validate(template, load_steps(session, template.id), roles)

    session.flush()
    session.refresh(template)
    return to_detail(session, template)


def delete_template(session: Session, user: IamUser, template_id: uuid.UUID) -> None:
    roles = load_roles(session)
    template = _writable(session, user, template_id, roles)
    now = utcnow()
    template.deleted_at = now
    template.updated_at = now
    for row in load_steps(session, template.id):
        row.deleted_at = now
        row.updated_at = now
    session.flush()


def add_step(
    session: Session,
    user: IamUser,
    template_id: uuid.UUID,
    payload: StepIn,
    position: int | None = None,
) -> TemplateDetail:
    roles = load_roles(session)
    template = _writable(session, user, template_id, roles)
    steps = load_steps(session, template.id)

    if position is None:
        insert_at = len(steps) + 1
    else:
        insert_at = position
    if insert_at < 1 or insert_at > len(steps) + 1:
        raise invalid(
            "STEP_POSITION_OUT_OF_RANGE",
            "insert position must be between 1 and step count + 1",
            position=insert_at,
            step_count=len(steps),
        )

    if payload.id is not None and any(payload.id == row.id for row in steps):
        raise invalid(
            "STEP_ID_DUPLICATE",
            "step id already exists in this template",
            step_id=str(payload.id),
        )

    new_row = _new_step_row(template, user, payload, seq=SEQ_OFFSET + 1)
    session.add(new_row)
    session.flush()

    proposed: list[StepDraft] = []
    ordered_rows = list(steps)
    ordered_rows.insert(insert_at - 1, new_row)
    for index, row in enumerate(ordered_rows, start=1):
        if row is new_row:
            proposed.append(
                StepDraft(
                    id=new_row.id,
                    seq=index,
                    name=payload.name,
                    exec_role=payload.exec_role,
                    due_rule=_json_dump(payload.due_rule),
                    condition=_json_dump(payload.condition),
                    depends_on=list(payload.depends_on),
                    is_required=payload.is_required,
                )
            )
        else:
            proposed.append(_step_drafts([row])[0])
            proposed[-1].seq = index

    raise_if_invalid(
        validate_draft(
            TemplateDraft(
                name=template.name,
                stage=template.stage,
                owner_role=template.owner_role,
                steps=proposed,
            ),
            roles,
        )
    )

    _write_step_order(session, ordered_rows)
    session.flush()
    session.refresh(template)
    return to_detail(session, template)


def _step_not_found(seq: int, template_id: uuid.UUID) -> ApiError:
    return ApiError(
        404, "STEP_NOT_FOUND", "step not found", seq=seq, template_id=str(template_id)
    )


def _find_step(session: Session, template: SopTemplate, seq: int) -> SopStep:
    for row in load_steps(session, template.id):
        if row.seq == seq:
            return row
    raise _step_not_found(seq, template.id)


def patch_step(
    session: Session,
    user: IamUser,
    template_id: uuid.UUID,
    seq: int,
    payload: StepPatch,
) -> TemplateDetail:
    roles = load_roles(session)
    template = _writable(session, user, template_id, roles)
    step = _find_step(session, template, seq)
    drafts = _step_drafts(load_steps(session, template.id))
    target = next(item for item in drafts if item.id == step.id)

    data = payload.model_dump(exclude_unset=True)
    if data.get("name") is not None:
        target.name = data["name"]
    if data.get("exec_role") is not None:
        target.exec_role = data["exec_role"]
    if data.get("due_rule") is not None:
        target.due_rule = _json_dump(payload.due_rule)
    if data.get("condition") is not None:
        target.condition = _json_dump(payload.condition)
    if data.get("depends_on") is not None:
        target.depends_on = list(payload.depends_on or [])
    if data.get("is_required") is not None:
        target.is_required = bool(payload.is_required)

    raise_if_invalid(
        validate_draft(
            TemplateDraft(
                name=template.name,
                stage=template.stage,
                owner_role=template.owner_role,
                steps=drafts,
            ),
            roles,
        )
    )

    step.name = target.name
    step.exec_role = target.exec_role
    step.due_rule = target.due_rule
    step.condition_expr = target.condition
    step.depends_on = [str(value) for value in target.depends_on]
    step.is_required = target.is_required
    step.updated_at = utcnow()
    template.updated_at = utcnow()
    session.flush()
    session.refresh(template)
    return to_detail(session, template)


def delete_step(
    session: Session, user: IamUser, template_id: uuid.UUID, seq: int
) -> TemplateDetail:
    roles = load_roles(session)
    template = _writable(session, user, template_id, roles)
    steps = load_steps(session, template.id)
    target = next((row for row in steps if row.seq == seq), None)
    if target is None:
        raise _step_not_found(seq, template.id)

    now = utcnow()
    target.deleted_at = now
    target.depends_on = []
    target.seq = target.seq + SEQ_OFFSET
    session.flush()

    remaining = [row for row in steps if row.id != target.id]
    for row in remaining:
        kept = [item for item in (row.depends_on or []) if str(item) != str(target.id)]
        if len(kept) != len(row.depends_on or []):
            row.depends_on = kept
            row.updated_at = now
    _write_step_order(session, remaining)
    _validate(template, remaining, roles)
    template.updated_at = now
    session.flush()
    session.refresh(template)
    return to_detail(session, template)


def reorder_steps(
    session: Session, user: IamUser, template_id: uuid.UUID, payload: ReorderRequest
) -> TemplateDetail:
    roles = load_roles(session)
    template = _writable(session, user, template_id, roles)
    steps = load_steps(session, template.id)
    by_id = {row.id: row for row in steps}

    requested = list(payload.step_ids)
    duplicates = sorted({str(item) for item in requested if requested.count(item) > 1})
    if duplicates:
        raise invalid(
            "STEP_ORDER_DUPLICATE",
            "step_ids must not repeat",
            duplicates=duplicates,
        )
    missing = [str(row.id) for row in steps if row.id not in set(requested)]
    unknown = [str(item) for item in requested if item not in by_id]
    if missing or unknown:
        raise invalid(
            "STEP_ORDER_MISMATCH",
            "step_ids must list every step of the template exactly once",
            step_count=len(steps),
            requested_count=len(requested),
            missing_step_ids=missing,
            unknown_step_ids=unknown,
        )

    ordered = [by_id[item] for item in requested]
    _write_step_order(session, ordered)
    _validate(template, ordered, roles)
    template.updated_at = utcnow()
    session.flush()
    session.refresh(template)
    return to_detail(session, template)


def publish_template(session: Session, template: SopTemplate, actor_id: str | None = None) -> SopTemplate:
    """Reserved for the publish work order; fixtures use it to build published versions."""
    roles = load_roles(session)
    steps = load_steps(session, template.id)
    raise_if_invalid(validate_draft(_template_draft(template, steps), roles))
    template.status = STATUS_PUBLISHED
    template.published_at = utcnow()
    template.updated_at = utcnow()
    session.flush()
    return template


def create_draft_copy(
    session: Session, user: IamUser, template_id: uuid.UUID
) -> TemplateDetail:
    roles = load_roles(session)
    source = get_template(session, user, template_id)
    ensure_can_edit(source, user, roles)
    if source.status != STATUS_PUBLISHED:
        raise conflict(
            "TEMPLATE_SOURCE_NOT_PUBLISHED",
            "a new draft can only be forked from a published version",
            status=source.status,
            required_status=STATUS_PUBLISHED,
        )

    source_steps = load_steps(session, source.id)
    id_map = {row.id: uuid.uuid4() for row in source_steps}

    draft = SopTemplate(
        org_id=source.org_id,
        site_id=source.site_id,
        name=source.name + " · 修订草稿",
        stage=source.stage,
        status=STATUS_DRAFT,
        owner_role=source.owner_role,
        version=source.version + 1,
        description=source.description,
        source_template_id=source.id,
        created_by=str(user.id),
    )
    session.add(draft)
    session.flush()

    for index, row in enumerate(source_steps, start=1):
        due_rule = dict(row.due_rule or {})
        if due_rule.get("type") == "after_step":
            mapped = id_map.get(uuid.UUID(str(due_rule.get("step_id"))))
            if mapped is not None:
                due_rule["step_id"] = str(mapped)
        session.add(
            SopStep(
                id=id_map[row.id],
                org_id=draft.org_id,
                site_id=draft.site_id,
                template_id=draft.id,
                seq=index,
                name=row.name,
                exec_role=row.exec_role,
                due_rule=due_rule,
                condition_expr=dict(row.condition_expr or {}),
                depends_on=[
                    str(id_map[uuid.UUID(str(item))]) for item in (row.depends_on or [])
                ],
                is_required=row.is_required,
                created_by=str(user.id),
            )
        )
    session.flush()
    _validate(draft, load_steps(session, draft.id), roles)
    session.flush()
    session.refresh(draft)
    return to_detail(session, draft)

