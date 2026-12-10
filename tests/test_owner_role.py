from __future__ import annotations

from app.models import RoleDictionary
from tests.support import create_template_row, step_spec


def test_owner_role_position_can_edit_its_own_draft(api, database):
    template_id = create_template_row(database, owner_role="event_specialist", steps=2)
    response = api("event_specialist").patch(
        f"/api/sop/templates/{template_id}", json={"name": "会务专员自己改"}
    )
    assert response.status_code == 200
    assert response.json()["owner_role"] == "event_specialist"


def test_other_editorial_position_cannot_edit_that_draft(api, database):
    template_id = create_template_row(database, owner_role="event_specialist", steps=1)
    response = api("leasing_advisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "招商顾问越权"}
    )
    assert response.status_code == 403
    assert response.json()["owner_role"] == "event_specialist"


def test_owner_role_change_moves_edit_rights(api, database):
    template_id = create_template_row(database, owner_role="event_specialist", steps=1)
    moved = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"owner_role": "space_steward"}
    )
    assert moved.status_code == 200
    assert moved.json()["owner_role"] == "space_steward"
    assert api("event_specialist").patch(
        f"/api/sop/templates/{template_id}", json={"name": "原岗位再改"}
    ).status_code == 403
    assert api("space_steward").patch(
        f"/api/sop/templates/{template_id}", json={"name": "新岗位再改"}
    ).status_code == 200


def test_unknown_owner_role_on_create_returns_422(api, database):
    payload = {"name": "未知负责岗位", "stage": "会员到访接待", "owner_role": "not_a_role"}
    response = api("ops_supervisor").post("/api/sop/templates", json=payload)
    assert response.status_code == 422
    errors = response.json()["errors"]
    assert any(item["code"] == "OWNER_ROLE_UNKNOWN" for item in errors)


def test_unknown_owner_role_on_patch_returns_422_and_keeps_old_role(api, database):
    template_id = create_template_row(database, owner_role="ops_supervisor", steps=1)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"owner_role": "not_a_role"}
    )
    assert response.status_code == 422
    detail = api("ops_supervisor").get(f"/api/sop/templates/{template_id}").json()
    assert detail["owner_role"] == "ops_supervisor"


def test_supervisor_may_create_a_draft_owned_by_a_read_only_position(api, database):
    payload = {"name": "前台接待模板", "stage": "会员到访接待", "owner_role": "front_desk"}
    response = api("ops_supervisor").post("/api/sop/templates", json=payload)
    assert response.status_code == 201
    template_id = response.json()["id"]
    assert api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "主管改前台模板"}
    ).status_code == 200
    assert api("front_desk").patch(
        f"/api/sop/templates/{template_id}", json={"name": "前台改自己模板"}
    ).status_code == 403


def test_site_bound_position_cannot_create_for_another_site(api, database):
    payload = {
        "name": "南馆模板",
        "stage": "会员到访接待",
        "owner_role": "event_specialist",
        "site_id": "site-demo-south",
    }
    response = api("event_specialist").post("/api/sop/templates", json=payload)
    assert response.status_code == 403
    assert "site_id" in response.json()


def test_all_site_position_can_create_for_another_site(api, database):
    payload = {
        "name": "南馆模板",
        "stage": "会员到访接待",
        "owner_role": "ops_supervisor",
        "site_id": "site-demo-south",
    }
    response = api("knowledge_admin").post("/api/sop/templates", json=payload)
    assert response.status_code == 201
    assert response.json()["site_id"] == "site-demo-south"


def test_draft_copy_keeps_the_owner_role(api, database):
    template_id = create_template_row(database, owner_role="space_steward", status="published", steps=2)
    response = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft")
    assert response.status_code == 201
    assert response.json()["owner_role"] == "space_steward"


def test_inactive_owner_role_blocks_edit(api, database):
    template_id = create_template_row(database, owner_role="event_specialist", steps=1)
    with database.session() as session:
        session.get(RoleDictionary, "event_specialist").is_active = False
        session.commit()
    response = api("event_specialist").patch(
        f"/api/sop/templates/{template_id}", json={"name": "停用岗位改名"}
    )
    assert response.status_code == 403


def test_steps_payload_can_mix_kept_and_new_ids(api, database):
    template_id = create_template_row(database, owner_role="event_specialist", steps=2)
    detail = api("event_specialist").get(f"/api/sop/templates/{template_id}").json()
    existing = detail["steps"][0]
    payload = {
        "steps": [
            step_spec(name="保留并改名", step_id=existing["id"]),
            step_spec(name="新增环节"),
        ]
    }
    response = api("event_specialist").patch(
        f"/api/sop/templates/{template_id}", json=payload
    )
    assert response.status_code == 200, response.text
    names = [step["name"] for step in response.json()["steps"]]
    assert names == ["保留并改名", "新增环节"]
    assert response.json()["steps"][0]["id"] == existing["id"]

