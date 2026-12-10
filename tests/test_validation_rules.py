from __future__ import annotations

import uuid

from tests.support import ALWAYS_CONDITION, RELATIVE_DUE_RULE, create_template_row, step_spec

BASE_TEMPLATE = {
    "name": "会员到访接待标准作业",
    "stage": "会员到访接待",
    "owner_role": "ops_supervisor",
}


def _create(api, **overrides):
    payload = {**BASE_TEMPLATE, **overrides}
    return api("ops_supervisor").post("/api/sop/templates", json=payload)


def _codes(response):
    body = response.json()
    assert "errors" in body, body
    return [item["code"] for item in body["errors"]]


def test_empty_stage_is_rejected_on_create(api):
    response = _create(api, stage="   ")
    assert response.status_code == 422
    assert "STAGE_NAME_EMPTY" in _codes(response)


def test_empty_stage_is_rejected_on_patch(api, database):
    template_id = create_template_row(database, steps=1)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}", json={"stage": ""}
    )
    assert response.status_code == 422
    assert "STAGE_NAME_EMPTY" in _codes(response)


def test_blank_template_name_is_rejected_by_the_schema(api):
    response = _create(api, name="")
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)


def test_unknown_exec_role_is_rejected_with_seq_and_role(api):
    response = _create(
        api,
        steps=[step_spec(name="环节1"), step_spec(name="环节2", exec_role="not_a_position")],
    )
    assert response.status_code == 422
    error = next(item for item in response.json()["errors"] if item["code"] == "EXEC_ROLE_UNKNOWN")
    assert error["seq"] == 2
    assert error["exec_role"] == "not_a_position"


def test_unknown_exec_role_on_step_patch_is_rejected(api, database):
    template_id = create_template_row(database, steps=2)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/2",
        json={"exec_role": "not_a_position"},
    )
    assert response.status_code == 422
    assert "EXEC_ROLE_UNKNOWN" in _codes(response)


def test_relative_due_rule_out_of_range_is_rejected(api):
    response = _create(
        api,
        steps=[step_spec(name="环节1", due_rule={"type": "relative", "offset_minutes": -1})],
    )
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)


def test_relative_due_rule_above_one_year_is_rejected(api):
    response = _create(
        api,
        steps=[step_spec(name="环节1", due_rule={"type": "relative", "offset_minutes": 525601})],
    )
    assert response.status_code == 422


def test_due_rule_rejects_unknown_extra_keys(api):
    response = _create(
        api,
        steps=[
            step_spec(
                name="环节1",
                due_rule={"type": "relative", "offset_minutes": 10, "grace_minutes": 5},
            )
        ],
    )
    assert response.status_code == 422


def test_absolute_due_rule_requires_a_timezone(api):
    response = _create(
        api,
        steps=[step_spec(name="环节1", due_rule={"type": "absolute", "at": "2026-12-01T09:00:00"})],
    )
    assert response.status_code == 422


def test_absolute_due_rule_with_offset_is_accepted(api):
    response = _create(
        api,
        steps=[
            step_spec(
                name="环节1",
                due_rule={"type": "absolute", "at": "2026-12-01T09:00:00+08:00"},
            )
        ],
    )
    assert response.status_code == 201, response.text
    assert response.json()["steps"][0]["due_rule"]["type"] == "absolute"


def test_after_step_due_rule_must_reference_a_step_of_the_template(api):
    stranger = uuid.uuid4()
    response = _create(
        api,
        steps=[
            step_spec(
                name="环节1",
                due_rule={"type": "after_step", "step_id": str(stranger), "offset_minutes": 5},
            )
        ],
    )
    assert response.status_code == 422
    error = next(item for item in response.json()["errors"] if item["code"] == "DUE_RULE_STEP_UNKNOWN")
    assert error["step_id"] == str(stranger)


def test_after_step_due_rule_accepts_a_sibling_step(api):
    second = uuid.uuid4()
    response = _create(
        api,
        steps=[
            step_spec(
                name="环节1",
                due_rule={"type": "after_step", "step_id": str(second), "offset_minutes": 5},
            ),
            step_spec(name="环节2", step_id=second),
        ],
    )
    assert response.status_code == 201, response.text


def test_condition_depth_above_five_is_rejected(api):
    nested = dict(ALWAYS_CONDITION)
    for _ in range(5):
        nested = {"kind": "not", "condition": nested}
    response = _create(api, steps=[step_spec(name="环节1", condition=nested)])
    assert response.status_code == 422
    error = next(item for item in response.json()["errors"] if item["code"] == "CONDITION_TOO_DEEP")
    assert error["depth"] == 6
    assert error["max_depth"] == 5


def test_condition_depth_at_five_is_accepted(api):
    nested = dict(ALWAYS_CONDITION)
    for _ in range(4):
        nested = {"kind": "not", "condition": nested}
    response = _create(api, steps=[step_spec(name="环节1", condition=nested)])
    assert response.status_code == 201, response.text


def test_condition_unknown_kind_is_rejected_by_the_schema(api):
    response = _create(api, steps=[step_spec(name="环节1", condition={"kind": "sometimes"})])
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)


def test_field_in_with_no_values_is_rejected(api):
    condition = {"kind": "field_in", "field": "guest.tier", "values": []}
    response = _create(api, steps=[step_spec(name="环节1", condition=condition)])
    assert response.status_code == 422


def test_all_with_no_children_is_rejected(api):
    response = _create(api, steps=[step_spec(name="环节1", condition={"kind": "all", "conditions": []})])
    assert response.status_code == 422


def test_duplicate_step_ids_in_one_payload_are_rejected(api):
    shared = uuid.uuid4()
    response = _create(
        api,
        steps=[
            step_spec(name="环节1", step_id=shared),
            step_spec(name="环节2", step_id=shared),
        ],
    )
    assert response.status_code == 422
    assert "STEP_ID_DUPLICATE" in _codes(response)


def test_too_many_steps_is_rejected_by_the_schema(api):
    steps = [step_spec(name=f"环节{index}") for index in range(201)]
    response = _create(api, steps=steps)
    assert response.status_code == 422


def test_unknown_top_level_field_is_rejected(api):
    response = _create(api, priority="high")
    assert response.status_code == 422


def test_multiple_domain_violations_are_reported_together(api):
    response = _create(
        api,
        stage="",
        steps=[step_spec(name="环节1", exec_role="not_a_position")],
    )
    codes = _codes(response)
    assert "STAGE_NAME_EMPTY" in codes
    assert "EXEC_ROLE_UNKNOWN" in codes


def test_condition_round_trip_preserves_nested_structure(api):
    condition = {
        "kind": "all",
        "conditions": [
            {"kind": "field_equals", "field": "guest.tier", "value": "gold"},
            {"kind": "any", "conditions": [{"kind": "always"}]},
        ],
    }
    response = _create(api, steps=[step_spec(name="环节1", condition=condition)])
    assert response.status_code == 201
    assert response.json()["steps"][0]["condition"] == condition


def test_due_rule_round_trip_preserves_relative_offset(api):
    response = _create(api, steps=[step_spec(name="环节1", due_rule=RELATIVE_DUE_RULE)])
    assert response.status_code == 201
    assert response.json()["steps"][0]["due_rule"] == RELATIVE_DUE_RULE

