from __future__ import annotations

import uuid

from app.seed import DEMO_ORG, DEMO_SITE_NORTH, DEMO_SITE_SOUTH, demo_user_id
from tests.support import create_template_row, step_ids, step_spec, template_row

DETAIL_KEYS = {
    "id",
    "org_id",
    "site_id",
    "name",
    "stage",
    "status",
    "owner_role",
    "version",
    "description",
    "source_template_id",
    "published_at",
    "created_at",
    "updated_at",
    "steps",
}
STEP_KEYS = {"id", "seq", "name", "exec_role", "due_rule", "condition", "depends_on", "is_required"}


def test_health_endpoint(anonymous):
    response = anonymous.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_returns_a_draft_with_audit_fields(api, database):
    payload = {
        "name": "会员到访接待标准作业",
        "stage": "会员到访接待",
        "owner_role": "ops_supervisor",
        "description": "虚构演示模板",
    }
    response = api("ops_supervisor").post("/api/sop/templates", json=payload)
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == DETAIL_KEYS
    assert body["status"] == "draft"
    assert body["version"] == 1
    assert body["org_id"] == DEMO_ORG
    assert body["site_id"] == DEMO_SITE_NORTH
    assert body["source_template_id"] is None
    assert body["published_at"] is None
    assert body["steps"] == []
    assert body["created_at"] and body["updated_at"]


def test_create_persists_steps_in_payload_order(api, database):
    ids = [uuid.uuid4() for _ in range(3)]
    payload = {
        "name": "三步模板",
        "stage": "会员到访接待",
        "owner_role": "ops_supervisor",
        "steps": [step_spec(name=f"环节{index + 1}", step_id=ids[index]) for index in range(3)],
    }
    response = api("ops_supervisor").post("/api/sop/templates", json=payload)
    assert response.status_code == 201
    steps = response.json()["steps"]
    assert [step["seq"] for step in steps] == [1, 2, 3]
    assert [step["id"] for step in steps] == [str(item) for item in ids]
    assert set(steps[0]) == STEP_KEYS


def test_create_records_creator_and_org_scope(api, database):
    response = api("knowledge_admin").post(
        "/api/sop/templates",
        json={"name": "知识库模板", "stage": "会员到访接待", "owner_role": "knowledge_admin"},
    )
    template_id = uuid.UUID(response.json()["id"])
    row = template_row(database, template_id)
    assert row["org_id"] == DEMO_ORG
    with database.session() as session:
        from app.models import SopTemplate

        stored = session.get(SopTemplate, template_id)
        assert stored.created_by == str(demo_user_id("knowledge_admin"))


def test_create_rejects_blank_name_via_schema(api, database):
    response = api("ops_supervisor").post(
        "/api/sop/templates",
        json={"name": "  ", "stage": "会员到访接待", "owner_role": "ops_supervisor"},
    )
    # whitespace-only names pass the schema min_length and are caught by the
    # domain rule, which also protects PATCH payloads.
    assert response.status_code == 422
    assert "TEMPLATE_NAME_EMPTY" in {item["code"] for item in response.json()["errors"]}


def test_get_returns_steps_ordered_by_seq(api, database):
    template_id = create_template_row(database, steps=3)
    ids = step_ids(database, template_id)
    api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(item) for item in reversed(ids)]},
    )
    body = api("ops_supervisor").get(f"/api/sop/templates/{template_id}").json()
    assert [step["seq"] for step in body["steps"]] == [1, 2, 3]
    assert [step["id"] for step in body["steps"]] == [str(item) for item in reversed(ids)]


def test_get_unknown_template_returns_404(api):
    response = api("ops_supervisor").get(f"/api/sop/templates/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["code"] == "TEMPLATE_NOT_FOUND"


def test_get_malformed_template_id_returns_422(api):
    response = api("ops_supervisor").get("/api/sop/templates/not-a-uuid")
    assert response.status_code == 422


def test_get_deleted_template_returns_404(api, database):
    template_id = create_template_row(database, steps=1)
    assert api("ops_supervisor").delete(f"/api/sop/templates/{template_id}").status_code == 204
    assert api("ops_supervisor").get(f"/api/sop/templates/{template_id}").status_code == 404


def test_patch_updates_only_supplied_fields(api, database):
    template_id = create_template_row(database, steps=2, name="原名", stage="原阶段")
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "新名"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "新名"
    assert body["stage"] == "原阶段"
    assert len(body["steps"]) == 2
    assert body["updated_at"] >= body["created_at"]


def test_patch_can_clear_the_description(api, database):
    template_id = create_template_row(database, steps=1)
    with database.session() as session:
        from app.models import SopTemplate

        session.get(SopTemplate, template_id).description = "旧说明"
        session.commit()
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"description": None}
    )
    assert response.status_code == 200
    assert response.json()["description"] is None


def test_patch_with_step_list_replaces_the_whole_list(api, database):
    template_id = create_template_row(database, steps=3)
    ids = step_ids(database, template_id)
    payload = {
        "steps": [
            step_spec(name="仅保留这一环", step_id=ids[2]),
            step_spec(name="另加一环"),
        ]
    }
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json=payload
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [step["seq"] for step in body["steps"]] == [1, 2]
    assert body["steps"][0]["id"] == str(ids[2])
    assert body["steps"][0]["name"] == "仅保留这一环"


def test_patch_step_list_to_empty_removes_all_steps(api, database):
    template_id = create_template_row(database, steps=2)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"steps": []}
    )
    assert response.status_code == 200, response.text
    assert response.json()["steps"] == []


def test_delete_soft_deletes_template_and_steps(api, database):
    template_id = create_template_row(database, steps=2)
    response = api("ops_supervisor").delete(f"/api/sop/templates/{template_id}")
    assert response.status_code == 204
    assert response.content == b""
    row = template_row(database, template_id)
    assert row["deleted_at"] is not None
    with database.session() as session:
        from app.models import SopStep
        from sqlalchemy import select

        steps = session.scalars(select(SopStep).where(SopStep.template_id == template_id)).all()
        assert steps and all(step.deleted_at is not None for step in steps)


def test_second_delete_returns_404(api, database):
    template_id = create_template_row(database, steps=1)
    api("ops_supervisor").delete(f"/api/sop/templates/{template_id}")
    assert api("ops_supervisor").delete(f"/api/sop/templates/{template_id}").status_code == 404


def test_patch_after_delete_returns_404(api, database):
    template_id = create_template_row(database, steps=1)
    api("ops_supervisor").delete(f"/api/sop/templates/{template_id}")
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "删除后改名"}
    )
    assert response.status_code == 404


def test_list_filters_by_status(api, database):
    draft_id = create_template_row(database, steps=1)
    published_id = create_template_row(database, status="published", steps=1)
    archived_id = create_template_row(database, status="archived", steps=1)
    drafts = api("ops_supervisor").get("/api/sop/templates", params={"status": "draft"}).json()
    ids = {item["id"] for item in drafts["items"]}
    assert str(draft_id) in ids
    assert str(published_id) not in ids
    assert str(archived_id) not in ids
    assert all(item["status"] == "draft" for item in drafts["items"])


def test_list_filters_by_owner_role(api, database):
    create_template_row(database, owner_role="event_specialist", steps=1)
    body = api("ops_supervisor").get(
        "/api/sop/templates", params={"owner_role": "event_specialist"}
    ).json()
    assert body["total"] == 1
    assert body["items"][0]["owner_role"] == "event_specialist"


def test_list_filters_by_exec_role_of_a_step(api, database):
    create_template_row(database, steps=[step_spec(name="会务环节", exec_role="event_specialist")])
    create_template_row(database, steps=[step_spec(name="管家环节", exec_role="space_steward")])
    body = api("ops_supervisor").get(
        "/api/sop/templates", params={"exec_role": "event_specialist"}
    ).json()
    assert body["total"] == 1
    assert body["items"][0]["name"] != ""
    detail = api("ops_supervisor").get(
        f"/api/sop/templates/{body['items'][0]['id']}"
    ).json()
    assert [step["name"] for step in detail["steps"]] == ["会务环节"]


def test_list_filters_by_site(api, database):
    create_template_row(database, site_id=DEMO_SITE_SOUTH, steps=1)
    body = api("ops_supervisor").get(
        "/api/sop/templates", params={"site_id": DEMO_SITE_SOUTH}
    ).json()
    assert body["total"] == 1
    assert body["items"][0]["site_id"] == DEMO_SITE_SOUTH


def test_list_scope_hides_other_sites_from_site_bound_roles(api, database):
    create_template_row(database, steps=1)
    create_template_row(database, site_id=DEMO_SITE_SOUTH, steps=1)
    north = api("front_desk").get("/api/sop/templates").json()
    assert north["total"] == 1
    assert north["items"][0]["site_id"] == DEMO_SITE_NORTH
    narrowed = api("front_desk").get(
        "/api/sop/templates", params={"site_id": DEMO_SITE_SOUTH}
    ).json()
    assert narrowed["total"] == 0


def test_list_scope_shows_every_site_to_all_site_roles(api, database):
    create_template_row(database, steps=1)
    create_template_row(database, site_id=DEMO_SITE_SOUTH, steps=1)
    body = api("ops_supervisor").get("/api/sop/templates").json()
    assert body["total"] == 2
    assert {item["site_id"] for item in body["items"]} == {DEMO_SITE_NORTH, DEMO_SITE_SOUTH}


def test_list_excludes_soft_deleted_rows(api, database):
    keep_id = create_template_row(database, steps=1)
    drop_id = create_template_row(database, steps=1)
    api("ops_supervisor").delete(f"/api/sop/templates/{drop_id}")
    body = api("ops_supervisor").get("/api/sop/templates").json()
    ids = {item["id"] for item in body["items"]}
    assert str(keep_id) in ids
    assert str(drop_id) not in ids


def test_list_excludes_other_organisations(api, database):
    create_template_row(database, org_id="org-other", site_id="site-other", steps=1)
    body = api("ops_supervisor").get("/api/sop/templates").json()
    assert body["total"] == 0


def test_list_pagination_reports_total_and_slices(api, database):
    for _ in range(3):
        create_template_row(database, steps=1)
    first = api("ops_supervisor").get(
        "/api/sop/templates", params={"page": 1, "page_size": 2}
    ).json()
    second = api("ops_supervisor").get(
        "/api/sop/templates", params={"page": 2, "page_size": 2}
    ).json()
    assert first["total"] == 3 and len(first["items"]) == 2
    assert first["page"] == 1 and first["page_size"] == 2
    assert second["total"] == 3 and len(second["items"]) == 1
    assert {item["id"] for item in first["items"]}.isdisjoint(
        {item["id"] for item in second["items"]}
    )


def test_list_rejects_invalid_page_size(api):
    assert api("ops_supervisor").get(
        "/api/sop/templates", params={"page_size": 0}
    ).status_code == 422
    assert api("ops_supervisor").get(
        "/api/sop/templates", params={"page_size": 101}
    ).status_code == 422


def test_list_rejects_unknown_status(api):
    response = api("ops_supervisor").get("/api/sop/templates", params={"status": "deleted"})
    assert response.status_code == 422


def test_created_template_is_immediately_listable_as_draft(api, database):
    created = api("ops_supervisor").post(
        "/api/sop/templates",
        json={"name": "即时可见", "stage": "会员到访接待", "owner_role": "ops_supervisor"},
    ).json()
    body = api("ops_supervisor").get("/api/sop/templates", params={"status": "draft"}).json()
    assert created["id"] in {item["id"] for item in body["items"]}

