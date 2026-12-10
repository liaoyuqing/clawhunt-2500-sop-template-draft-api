from __future__ import annotations

import uuid

import pytest

from app.models import IamUser
from app.seed import DEMO_ORG, DEMO_SITE_NORTH
from tests.support import create_template_row, step_ids, step_spec

MUTATIONS = {
    "patch_template": lambda client, tid, database: client.patch(
        f"/api/sop/templates/{tid}", json={"name": "前台改名"}
    ),
    "delete_template": lambda client, tid, database: client.delete(
        f"/api/sop/templates/{tid}"
    ),
    "append_step": lambda client, tid, database: client.post(
        f"/api/sop/templates/{tid}/steps", json=step_spec(name="前台追加步骤")
    ),
    "insert_step": lambda client, tid, database: client.post(
        f"/api/sop/templates/{tid}/steps/1", json=step_spec(name="前台插入步骤")
    ),
    "patch_step": lambda client, tid, database: client.patch(
        f"/api/sop/templates/{tid}/steps/1", json={"name": "前台改步骤"}
    ),
    "delete_step": lambda client, tid, database: client.delete(
        f"/api/sop/templates/{tid}/steps/1"
    ),
    "reorder_steps": lambda client, tid, database: client.put(
        f"/api/sop/templates/{tid}/steps/order",
        json={"step_ids": [str(item) for item in reversed(step_ids(database, tid))]},
    ),
    "fork_draft": lambda client, tid, database: client.post(
        f"/api/sop/templates/{tid}/draft"
    ),
}


@pytest.mark.parametrize("operation", sorted(MUTATIONS))
def test_front_desk_edit_of_a_draft_returns_403(api, database, operation):
    '''AC4: a front-desk account may read drafts but never edit them.'''
    template_id = create_template_row(database, status="draft", steps=3)
    response = MUTATIONS[operation](api("front_desk"), template_id, database)
    assert response.status_code == 403, response.text
    body = response.json()
    assert body["code"] == "EDIT_FORBIDDEN"
    assert body["role"] == "front_desk"
    assert body["owner_role"] == "ops_supervisor"
    assert body["always_allowed"] == ["knowledge_admin", "ops_supervisor"]


def test_front_desk_edit_of_its_own_draft_still_returns_403(api, database):
    '''can_edit_sop=false outranks ownership: the owner-role gate is not a bypass.'''
    template_id = create_template_row(database, owner_role="front_desk", steps=2)
    response = api("front_desk").patch(
        f"/api/sop/templates/{template_id}", json={"name": "自己的草稿也不能改"}
    )
    assert response.status_code == 403
    assert response.json()["owner_role"] == "front_desk"


def test_front_desk_cannot_create_a_template(api, database):
    payload = {
        "name": "前台自建模板",
        "stage": "会员到访接待",
        "owner_role": "front_desk",
    }
    response = api("front_desk").post("/api/sop/templates", json=payload)
    assert response.status_code == 403
    assert response.json()["code"] == "EDIT_FORBIDDEN"


def test_front_desk_can_read_list_and_detail(api, database):
    template_id = create_template_row(database, status="published", steps=2)
    detail = api("front_desk").get(f"/api/sop/templates/{template_id}")
    assert detail.status_code == 200
    listing = api("front_desk").get("/api/sop/templates")
    assert listing.status_code == 200
    assert template_id and any(item["id"] == str(template_id) for item in listing.json()["items"])


def test_auditor_cannot_edit_a_draft(api, database):
    template_id = create_template_row(database, owner_role="auditor", steps=1)
    response = api("auditor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "审计员改名"}
    )
    assert response.status_code == 403
    assert response.json()["role"] == "auditor"


def test_role_missing_from_the_dictionary_returns_403(api, database):
    intern_id = uuid.uuid4()
    with database.session() as session:
        session.add(
            IamUser(
                id=intern_id,
                org_id=DEMO_ORG,
                site_id=DEMO_SITE_NORTH,
                role_code="intern",
                display_name="未登记岗位",
            )
        )
        session.commit()
    template_id = create_template_row(database, steps=1)
    response = api(intern_id).patch(
        f"/api/sop/templates/{template_id}", json={"name": "未登记岗位改名"}
    )
    assert response.status_code == 403
    assert response.json()["role"] == "intern"


def test_missing_identity_header_returns_401(anonymous):
    response = anonymous.get("/api/sop/templates")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_unknown_identity_returns_401(anonymous):
    response = anonymous.get(
        "/api/sop/templates", headers={"X-Stub-User": str(uuid.uuid4())}
    )
    assert response.status_code == 401


def test_malformed_identity_returns_401(anonymous):
    response = anonymous.get("/api/sop/templates", headers={"X-Stub-User": "not-a-uuid"})
    assert response.status_code == 401
    assert response.json()["code"] == "MALFORMED_IDENTITY"


def test_forbidden_edit_does_not_mutate_the_draft(api, database):
    template_id = create_template_row(database, steps=1, name="原名")
    api("front_desk").patch(f"/api/sop/templates/{template_id}", json={"name": "被拒的改名"})
    detail = api("ops_supervisor").get(f"/api/sop/templates/{template_id}").json()
    assert detail["name"] == "原名"
    assert len(detail["steps"]) == 1


def test_forbidden_step_edit_leaves_seq_untouched(api, database):
    template_id = create_template_row(database, steps=3)
    ids = step_ids(database, template_id)
    api("front_desk").delete(f"/api/sop/templates/{template_id}/steps/1")
    detail = api("ops_supervisor").get(f"/api/sop/templates/{template_id}").json()
    assert [step["id"] for step in detail["steps"]] == [str(item) for item in ids]

