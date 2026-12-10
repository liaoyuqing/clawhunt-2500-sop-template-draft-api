from __future__ import annotations

import uuid
from typing import Any, Callable

import pytest

from tests.support import (
    create_template_row,
    default_steps,
    step_ids,
    step_spec,
    template_row,
)

STATUSES = ("draft", "published", "archived")


def op_patch(api, template_id: uuid.UUID, database) -> Any:
    return api("knowledge_admin").patch(
        f"/api/sop/templates/{template_id}", json={"name": "修订后的名称"}
    )


def op_delete(api, template_id: uuid.UUID, database) -> Any:
    return api("knowledge_admin").delete(f"/api/sop/templates/{template_id}")


def op_append_step(api, template_id: uuid.UUID, database) -> Any:
    return api("knowledge_admin").post(
        f"/api/sop/templates/{template_id}/steps",
        json=step_spec(name="新增步骤"),
    )


def op_insert_step(api, template_id: uuid.UUID, database) -> Any:
    return api("knowledge_admin").post(
        f"/api/sop/templates/{template_id}/steps/1",
        json=step_spec(name="插入步骤"),
    )


def op_patch_step(api, template_id: uuid.UUID, database) -> Any:
    return api("knowledge_admin").patch(
        f"/api/sop/templates/{template_id}/steps/1",
        json={"name": "改步骤名"},
    )


def op_delete_step(api, template_id: uuid.UUID, database) -> Any:
    return api("knowledge_admin").delete(f"/api/sop/templates/{template_id}/steps/1")


def op_reorder(api, template_id: uuid.UUID, database) -> Any:
    ids = step_ids(database, template_id)
    return api("knowledge_admin").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(item) for item in reversed(ids)]},
    )


def op_fork_draft(api, template_id: uuid.UUID, database) -> Any:
    return api("knowledge_admin").post(f"/api/sop/templates/{template_id}/draft")


OPERATIONS: dict[str, Callable[..., Any]] = {
    "patch_template": op_patch,
    "delete_template": op_delete,
    "append_step": op_append_step,
    "insert_step": op_insert_step,
    "patch_step": op_patch_step,
    "delete_step": op_delete_step,
    "reorder_steps": op_reorder,
}

FORK_OPERATIONS: dict[str, Callable[..., Any]] = {"fork_draft": op_fork_draft}


@pytest.mark.parametrize("operation", sorted(OPERATIONS))
def test_published_template_rejects_every_mutation_with_409(api, database, operation):
    template_id = create_template_row(database, status="published", steps=3)
    response = OPERATIONS[operation](api, template_id, database)
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "TEMPLATE_NOT_DRAFT"
    assert body["status"] == "published"
    assert body["allowed_status"] == ["draft"]


def test_patch_published_template_returns_409(api, database):
    template_id = create_template_row(database, status="published", steps=2)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"stage": "另一个阶段"}
    )
    assert response.status_code == 409
    row = template_row(database, template_id)
    assert row is not None
    assert row["status"] == "published"


def test_delete_published_template_returns_409_and_keeps_row(api, database):
    template_id = create_template_row(database, status="published", steps=1)
    response = api("ops_supervisor").delete(f"/api/sop/templates/{template_id}")
    assert response.status_code == 409
    row = template_row(database, template_id)
    assert row is not None
    assert row["deleted_at"] is None


def test_published_template_is_still_readable(api, database):
    template_id = create_template_row(database, status="published", steps=2)
    response = api("front_desk").get(f"/api/sop/templates/{template_id}")
    assert response.status_code == 200
    assert response.json()["status"] == "published"


def test_archived_template_rejects_patch_with_409(api, database):
    template_id = create_template_row(database, status="archived", steps=1)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "归档后改名"}
    )
    assert response.status_code == 409
    assert response.json()["status"] == "archived"


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("operation", sorted(OPERATIONS) + sorted(FORK_OPERATIONS))
def test_state_machine_matrix(api, database, status, operation):
    """3 template states x 8 operations = 24 cells.

    Seven mutating operations succeed only on a draft; forking a new draft
    succeeds only when the source is published.
    """
    template_id = create_template_row(database, status=status, steps=3)
    registry = {**OPERATIONS, **FORK_OPERATIONS}
    response = registry[operation](api, template_id, database)
    if operation in FORK_OPERATIONS:
        if status == "published":
            assert response.status_code == 201, response.text
        else:
            assert response.status_code == 409, response.text
            assert response.json()["code"] == "TEMPLATE_SOURCE_NOT_PUBLISHED"
        return
    if status == "draft":
        assert response.status_code in (200, 201, 204), response.text
    else:
        assert response.status_code == 409, response.text
        assert response.json()["code"] in {
            "TEMPLATE_NOT_DRAFT",
            "TEMPLATE_SOURCE_NOT_PUBLISHED",
        }


def test_role_gate_beats_state_gate(api, database):
    """A front-desk account gets 403 on a published template, not 409."""
    template_id = create_template_row(database, status="published", steps=1)
    response = api("front_desk").patch(
        f"/api/sop/templates/{template_id}", json={"name": "前台改名"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "EDIT_FORBIDDEN"


def test_state_gate_beats_domain_validation(api, database):
    """A published template answers 409 before exec_role is validated."""
    template_id = create_template_row(database, status="published", steps=1)
    response = api("ops_supervisor").post(
        f"/api/sop/templates/{template_id}/steps",
        json=step_spec(name="越权岗位步骤", exec_role="not_a_position"),
    )
    assert response.status_code == 409
    assert response.json()["code"] == "TEMPLATE_NOT_DRAFT"


def test_draft_template_accepts_patch(api, database):
    template_id = create_template_row(database, status="draft", steps=1)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "草稿可改"}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "草稿可改"

