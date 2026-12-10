from __future__ import annotations

import pytest

from app.models import RoleDictionary
from app.seed import DEMO_SITE_SOUTH
from tests.support import ROLE_CODES, create_template_row

EDIT_ANY = {"ops_supervisor", "knowledge_admin"}
OWN_DRAFT_EDITORS = {"event_specialist", "leasing_advisor", "space_steward"}
READ_ONLY = {"front_desk", "auditor"}


def _expected_edit(role: str, owner_role: str) -> int:
    if role in EDIT_ANY:
        return 200
    if role in OWN_DRAFT_EDITORS and owner_role == role:
        return 200
    return 403


@pytest.mark.parametrize("role", ROLE_CODES)
@pytest.mark.parametrize("owner_role", ["ops_supervisor", "event_specialist", "front_desk"])
def test_edit_permission_matrix(api, database, role, owner_role):
    '''7 roles x 3 owner roles = 21 cells, asserted one by one.'''
    template_id = create_template_row(database, owner_role=owner_role, steps=2)
    response = api(role).patch(
        f"/api/sop/templates/{template_id}", json={"name": f"{role} 改名"}
    )
    expected = _expected_edit(role, owner_role)
    assert response.status_code == expected, (role, owner_role, response.text)
    if expected == 403:
        assert response.json()["code"] == "EDIT_FORBIDDEN"
    else:
        assert response.json()["name"] == f"{role} 改名"


@pytest.mark.parametrize("role", ROLE_CODES)
def test_create_permission_matrix(api, database, role):
    '''7 roles x 1 self-owned draft = 7 cells.'''
    payload = {"name": f"{role} 的模板", "stage": "会员到访接待", "owner_role": role}
    response = api(role).post("/api/sop/templates", json=payload)
    if role in EDIT_ANY or role in OWN_DRAFT_EDITORS:
        assert response.status_code == 201, response.text
        assert response.json()["owner_role"] == role
    else:
        assert response.status_code == 403, response.text


def test_all_site_roles_read_across_sites(api, database):
    template_id = create_template_row(database, site_id=DEMO_SITE_SOUTH, steps=1)
    for key in ("ops_supervisor", "knowledge_admin", "auditor"):
        response = api(key).get(f"/api/sop/templates/{template_id}")
        assert response.status_code == 200, (key, response.text)


def test_site_bound_roles_read_only_their_site(api, database):
    template_id = create_template_row(database, site_id=DEMO_SITE_SOUTH, steps=1)
    for key in ("front_desk", "event_specialist", "space_steward", "leasing_advisor"):
        response = api(key).get(f"/api/sop/templates/{template_id}")
        assert response.status_code == 404, (key, response.text)
        assert response.json()["code"] == "TEMPLATE_NOT_FOUND"


def test_cross_site_edit_is_404_not_403(api, database):
    template_id = create_template_row(
        database, owner_role="event_specialist", site_id=DEMO_SITE_SOUTH, steps=1
    )
    response = api("event_specialist").patch(
        f"/api/sop/templates/{template_id}", json={"name": "跨馆改名"}
    )
    assert response.status_code == 404


def test_all_site_role_edits_a_draft_from_another_site(api, database):
    template_id = create_template_row(database, site_id=DEMO_SITE_SOUTH, steps=1)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "跨馆改名"}
    )
    assert response.status_code == 200
    assert response.json()["site_id"] == DEMO_SITE_SOUTH


def test_cross_org_access_is_404_for_an_all_site_role(api, database):
    template_id = create_template_row(database, steps=1)
    response = api("ops_supervisor@other").get(f"/api/sop/templates/{template_id}")
    assert response.status_code == 404


def test_inactive_role_loses_owner_edit_right(api, database):
    template_id = create_template_row(database, owner_role="leasing_advisor", steps=1)
    allowed = api("leasing_advisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "未停用前"}
    )
    assert allowed.status_code == 200
    with database.session() as session:
        row = session.get(RoleDictionary, "leasing_advisor")
        row.is_active = False
        session.commit()
    blocked = api("leasing_advisor").patch(
        f"/api/sop/templates/{template_id}", json={"name": "停用后"}
    )
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "EDIT_FORBIDDEN"


def test_unknown_role_cannot_create(api, database):
    payload = {"name": "未登记岗位模板", "stage": "会员到访接待", "owner_role": "intern"}
    response = api("ops_supervisor").post("/api/sop/templates", json=payload)
    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "OWNER_ROLE_UNKNOWN"

