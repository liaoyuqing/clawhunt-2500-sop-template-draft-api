from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app import service
from app.db import get_db
from app.deps import current_user
from app.models import IamUser
from app.schemas import (
    ReorderRequest,
    StepIn,
    StepPatch,
    TemplateCreate,
    TemplateDetail,
    TemplatePage,
    TemplatePatch,
)

router = APIRouter(prefix="/api/sop", tags=["sop-templates"])

ERROR_RESPONSES = {
    401: {"description": "missing or unknown identity"},
    403: {"description": "role not allowed to edit this draft"},
    404: {"description": "template not found in caller scope"},
    409: {"description": "template is not a draft"},
    422: {"description": "payload or template state failed validation"},
}


@router.post(
    "/templates",
    response_model=TemplateDetail,
    status_code=201,
    summary="Create a SOP template draft",
    responses=ERROR_RESPONSES,
)
def create_template(
    payload: TemplateCreate,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplateDetail:
    detail = service.create_template(session, user, payload)
    session.commit()
    return detail


@router.get(
    "/templates",
    response_model=TemplatePage,
    summary="List SOP templates filtered by status, site and responsible position",
    responses=ERROR_RESPONSES,
)
def list_templates(
    status: Literal["draft", "published", "archived"] | None = Query(default=None),
    site_id: str | None = Query(default=None, max_length=64),
    exec_role: str | None = Query(default=None, max_length=64),
    owner_role: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplatePage:
    return service.list_templates(
        session, user, status, site_id, exec_role, owner_role, page, page_size
    )


@router.get(
    "/templates/{template_id}",
    response_model=TemplateDetail,
    summary="Read one template with its steps ordered by seq",
    responses=ERROR_RESPONSES,
)
def get_template(
    template_id: uuid.UUID,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplateDetail:
    return service.get_detail(session, user, template_id)


@router.patch(
    "/templates/{template_id}",
    response_model=TemplateDetail,
    summary="Update a draft template (published versions answer 409)",
    responses=ERROR_RESPONSES,
)
def patch_template(
    template_id: uuid.UUID,
    payload: TemplatePatch,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplateDetail:
    detail = service.patch_template(session, user, template_id, payload)
    session.commit()
    return detail


@router.delete(
    "/templates/{template_id}",
    status_code=204,
    response_class=Response,
    summary="Soft delete a draft template",
    responses=ERROR_RESPONSES,
)
def delete_template(
    template_id: uuid.UUID,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> Response:
    service.delete_template(session, user, template_id)
    session.commit()
    return Response(status_code=204)


@router.post(
    "/templates/{template_id}/steps",
    response_model=TemplateDetail,
    status_code=201,
    summary="Append a step to a draft template",
    responses=ERROR_RESPONSES,
)
def append_step(
    template_id: uuid.UUID,
    payload: StepIn,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplateDetail:
    detail = service.add_step(session, user, template_id, payload)
    session.commit()
    return detail


@router.post(
    "/templates/{template_id}/steps/{seq}",
    response_model=TemplateDetail,
    status_code=201,
    summary="Insert a step at the given seq, shifting later steps",
    responses=ERROR_RESPONSES,
)
def insert_step(
    template_id: uuid.UUID,
    seq: int,
    payload: StepIn,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplateDetail:
    detail = service.add_step(session, user, template_id, payload, position=seq)
    session.commit()
    return detail


@router.patch(
    "/templates/{template_id}/steps/{seq}",
    response_model=TemplateDetail,
    summary="Update one step of a draft template",
    responses=ERROR_RESPONSES,
)
def patch_step(
    template_id: uuid.UUID,
    seq: int,
    payload: StepPatch,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplateDetail:
    detail = service.patch_step(session, user, template_id, seq, payload)
    session.commit()
    return detail


@router.delete(
    "/templates/{template_id}/steps/{seq}",
    status_code=204,
    response_class=Response,
    summary="Delete one step and resequence the remaining steps",
    responses=ERROR_RESPONSES,
)
def delete_step(
    template_id: uuid.UUID,
    seq: int,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> Response:
    service.delete_step(session, user, template_id, seq)
    session.commit()
    return Response(status_code=204)


@router.put(
    "/templates/{template_id}/steps/order",
    response_model=TemplateDetail,
    summary="Reorder steps and resequence them 1..N",
    responses=ERROR_RESPONSES,
)
def reorder_steps(
    template_id: uuid.UUID,
    payload: ReorderRequest,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplateDetail:
    detail = service.reorder_steps(session, user, template_id, payload)
    session.commit()
    return detail


@router.post(
    "/templates/{template_id}/draft",
    response_model=TemplateDetail,
    status_code=201,
    summary="Fork a published version into a new draft",
    responses=ERROR_RESPONSES,
)
def create_draft(
    template_id: uuid.UUID,
    session: Session = Depends(get_db),
    user: IamUser = Depends(current_user),
) -> TemplateDetail:
    detail = service.create_draft_copy(session, user, template_id)
    session.commit()
    return detail

