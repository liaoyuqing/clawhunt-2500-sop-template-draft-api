from __future__ import annotations

import uuid

from tests.support import create_template_row, step_spec, template_row


def test_forking_a_published_version_creates_the_next_draft(api, database):
    template_id = create_template_row(database, status="published", steps=3)
    response = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "draft"
    assert body["version"] == 2
    assert body["source_template_id"] == str(template_id)
    assert body["name"].endswith(" · 修订草稿")
    assert body["owner_role"] == "ops_supervisor"
    assert body["site_id"] == "site-demo-north"
    assert body["published_at"] is None
    assert len(body["steps"]) == 3
    assert [step["seq"] for step in body["steps"]] == [1, 2, 3]


def test_forked_steps_get_new_ids_and_remapped_dependencies(api, database):
    ids = [uuid.uuid4() for _ in range(3)]
    specs = [
        step_spec(name="甲", step_id=ids[0]),
        step_spec(name="乙", step_id=ids[1], depends_on=[ids[0]]),
        step_spec(name="丙", step_id=ids[2], depends_on=[ids[1]]),
    ]
    template_id = create_template_row(database, status="published", steps=specs)
    body = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft").json()
    copied_ids = [uuid.UUID(step["id"]) for step in body["steps"]]
    assert set(copied_ids).isdisjoint(set(ids))
    assert body["steps"][0]["depends_on"] == []
    assert body["steps"][1]["depends_on"] == [str(copied_ids[0])]
    assert body["steps"][2]["depends_on"] == [str(copied_ids[1])]


def test_fork_remaps_after_step_due_rules(api, database):
    ids = [uuid.uuid4() for _ in range(2)]
    specs = [
        step_spec(name="甲", step_id=ids[0]),
        step_spec(
            name="乙",
            step_id=ids[1],
            due_rule={"type": "after_step", "step_id": str(ids[0]), "offset_minutes": 15},
        ),
    ]
    template_id = create_template_row(database, status="published", steps=specs)
    body = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft").json()
    copied_ids = [step["id"] for step in body["steps"]]
    due_rule = body["steps"][1]["due_rule"]
    assert due_rule["type"] == "after_step"
    assert due_rule["step_id"] == copied_ids[0]
    assert due_rule["step_id"] != str(ids[0])


def test_fork_preserves_due_rules_conditions_and_flags(api, database):
    condition = {"kind": "field_equals", "field": "guest.tier", "value": "gold"}
    specs = [
        step_spec(
            name="甲",
            exec_role="event_specialist",
            condition=condition,
            is_required=False,
        )
    ]
    template_id = create_template_row(database, status="published", steps=specs)
    step = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft").json()["steps"][0]
    assert step["exec_role"] == "event_specialist"
    assert step["condition"] == condition
    assert step["is_required"] is False


def test_fork_leaves_the_published_source_untouched(api, database):
    template_id = create_template_row(database, status="published", steps=2, name="已发布母版")
    copied = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft").json()
    api("ops_supervisor").patch(
        f"/api/sop/templates/{copied['id']}", json={"name": "修订后的草稿"}
    )
    source = api("ops_supervisor").get(f"/api/sop/templates/{template_id}").json()
    assert source["status"] == "published"
    assert source["name"] == "已发布母版"
    assert source["version"] == 1
    assert len(source["steps"]) == 2
    assert template_row(database, uuid.UUID(copied["id"]))["source_template_id"] == template_id


def test_forked_draft_is_editable(api, database):
    template_id = create_template_row(database, status="published", steps=1)
    copied = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft").json()
    patched = api("ops_supervisor").patch(
        f"/api/sop/templates/{copied['id']}", json={"name": "改过的修订稿"}
    )
    assert patched.status_code == 200
    appended = api("ops_supervisor").post(
        f"/api/sop/templates/{copied['id']}/steps", json=step_spec(name="新增修订环节")
    )
    assert appended.status_code == 201
    assert [step["seq"] for step in appended.json()["steps"]] == [1, 2]


def test_forking_a_draft_returns_409(api, database):
    template_id = create_template_row(database, status="draft", steps=1)
    response = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft")
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "TEMPLATE_SOURCE_NOT_PUBLISHED"
    assert body["status"] == "draft"
    assert body["required_status"] == "published"


def test_forking_an_archived_version_returns_409(api, database):
    template_id = create_template_row(database, status="archived", steps=1)
    response = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft")
    assert response.status_code == 409
    assert response.json()["status"] == "archived"


def test_forking_an_unknown_template_returns_404(api):
    response = api("ops_supervisor").post(f"/api/sop/templates/{uuid.uuid4()}/draft")
    assert response.status_code == 404


def test_front_desk_cannot_fork_a_published_version(api, database):
    template_id = create_template_row(database, status="published", steps=1)
    response = api("front_desk").post(f"/api/sop/templates/{template_id}/draft")
    assert response.status_code == 403


def test_forking_a_version_two_published_template_bumps_to_three(api, database):
    template_id = create_template_row(database, status="published", steps=1)
    first = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft").json()
    assert first["version"] == 2
    with database.session() as session:
        from app import service
        from app.models import SopTemplate

        row = session.get(SopTemplate, uuid.UUID(first["id"]))
        service.publish_template(session, row)
        session.commit()
    second = api("ops_supervisor").post(f"/api/sop/templates/{first['id']}/draft")
    assert second.status_code == 201
    assert second.json()["version"] == 3
    assert second.json()["source_template_id"] == first["id"]


def test_forked_draft_shows_up_in_the_draft_list(api, database):
    template_id = create_template_row(database, status="published", steps=1)
    copied = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft").json()
    drafts = api("ops_supervisor").get("/api/sop/templates", params={"status": "draft"}).json()
    assert copied["id"] in {item["id"] for item in drafts["items"]}
    published = api("ops_supervisor").get(
        "/api/sop/templates", params={"status": "published"}
    ).json()
    assert str(template_id) in {item["id"] for item in published["items"]}


def test_fork_from_another_site_is_allowed_for_all_site_roles(api, database):
    template_id = create_template_row(database, status="published", site_id="site-demo-south", steps=1)
    response = api("ops_supervisor").post(f"/api/sop/templates/{template_id}/draft")
    assert response.status_code == 201
    assert response.json()["site_id"] == "site-demo-south"


def test_fork_from_another_site_is_404_for_site_bound_roles(api, database):
    template_id = create_template_row(database, status="published", site_id="site-demo-south", steps=1)
    response = api("event_specialist").post(f"/api/sop/templates/{template_id}/draft")
    assert response.status_code == 404

