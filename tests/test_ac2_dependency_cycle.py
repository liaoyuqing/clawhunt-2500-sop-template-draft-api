from __future__ import annotations

import uuid

from app.validation import find_cycle
from tests.support import (
    create_template_row,
    raw_step_rows,
    step_ids,
    step_spec,
)


def _chain(database, length: int = 3, status: str = "draft"):
    ids = [uuid.uuid4() for _ in range(length)]
    specs = []
    for index, step_id in enumerate(ids):
        specs.append(
            step_spec(
                name=f"环节{index + 1}",
                step_id=step_id,
                depends_on=[ids[index - 1]] if index else [],
            )
        )
    template_id = create_template_row(database, status=status, steps=specs)
    return template_id, ids


def test_three_step_cycle_returns_422_and_names_the_cycle(api, database):
    template_id, ids = _chain(database, 3)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/1",
        json={"depends_on": [str(ids[2])]},
    )
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "TEMPLATE_VALIDATION_FAILED"
    error = next(item for item in body["errors"] if item["code"] == "DEPENDS_ON_CYCLE")
    assert len(error["cycle"]) == 3
    assert set(body["cycle"]) == {1, 2, 3}
    assert set(body["cycle_step_ids"]) == {str(item) for item in ids}
    assert [entry["seq"] for entry in body["cycle_steps"]] == error["cycle"]
    assert {entry["name"] for entry in body["cycle_steps"]} == {"环节1", "环节2", "环节3"}


def test_cycle_path_is_closed_and_starts_at_the_patched_step(api, database):
    template_id, ids = _chain(database, 3)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/1",
        json={"depends_on": [str(ids[2])]},
    )
    body = response.json()
    assert response.status_code == 422
    path = body["cycle_step_ids"]
    assert path[0] == str(ids[0])
    assert set(path) == {str(ids[0]), str(ids[1]), str(ids[2])}


def test_two_step_cycle_returns_422(api, database):
    template_id, ids = _chain(database, 2)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/1",
        json={"depends_on": [str(ids[1])]},
    )
    assert response.status_code == 422
    body = response.json()
    assert len(body["cycle"]) == 2
    assert set(body["cycle_step_ids"]) == {str(ids[0]), str(ids[1])}


def test_self_dependency_returns_422(api, database):
    template_id, ids = _chain(database, 2)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/1",
        json={"depends_on": [str(ids[0])]},
    )
    assert response.status_code == 422
    codes = {item["code"] for item in response.json()["errors"]}
    assert "DEPENDS_ON_SELF" in codes


def test_unknown_dependency_returns_422(api, database):
    template_id, _ids = _chain(database, 2)
    stranger = uuid.uuid4()
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/2",
        json={"depends_on": [str(stranger)]},
    )
    assert response.status_code == 422
    errors = response.json()["errors"]
    unknown = next(item for item in errors if item["code"] == "DEPENDS_ON_UNKNOWN")
    assert unknown["step_id"] == str(stranger)
    assert unknown["seq"] == 2


def test_dependency_on_another_template_step_is_rejected(api, database):
    other_id, other_ids = _chain(database, 2)
    template_id, _ids = _chain(database, 2)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/2",
        json={"depends_on": [str(other_ids[0])]},
    )
    assert response.status_code == 422
    assert response.json()["errors"][0]["code"] == "DEPENDS_ON_UNKNOWN"


def test_cycle_detected_when_replacing_the_whole_step_list(api, database):
    template_id, ids = _chain(database, 2)
    payload = {
        "steps": [
            step_spec(name="环节1", step_id=ids[0], depends_on=[ids[1]]),
            step_spec(name="环节2", step_id=ids[1], depends_on=[ids[0]]),
        ]
    }
    response = api("ops_supervisor").patch(f"/api/sop/templates/{template_id}", json=payload)
    assert response.status_code == 422
    assert len(response.json()["cycle_step_ids"]) == 2


def test_cycle_detected_on_create(api, database):
    first = uuid.uuid4()
    second = uuid.uuid4()
    payload = {
        "name": "环状模板",
        "stage": "会员活动执行",
        "owner_role": "ops_supervisor",
        "steps": [
            step_spec(name="甲", step_id=first, depends_on=[second]),
            step_spec(name="乙", step_id=second, depends_on=[first]),
        ],
    }
    response = api("ops_supervisor").post("/api/sop/templates", json=payload)
    assert response.status_code == 422
    assert set(response.json()["cycle_step_ids"]) == {str(first), str(second)}


def test_failed_cyclic_patch_does_not_persist(api, database):
    template_id, ids = _chain(database, 3)
    api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/1",
        json={"depends_on": [str(ids[2])]},
    )
    rows = {row["seq"]: row for row in raw_step_rows(database, template_id)}
    assert rows[1]["depends_on"] == []
    assert rows[2]["depends_on"] == [str(ids[0])]
    assert rows[3]["depends_on"] == [str(ids[1])]


def test_linear_dependency_chain_is_accepted(api, database):
    template_id, ids = _chain(database, 4)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/4",
        json={"name": "环节4（改名）"},
    )
    assert response.status_code == 200
    assert [step["seq"] for step in response.json()["steps"]] == [1, 2, 3, 4]


def test_diamond_dependency_is_not_a_cycle(api, database):
    ids = [uuid.uuid4() for _ in range(4)]
    specs = [
        step_spec(name="A", step_id=ids[0]),
        step_spec(name="B", step_id=ids[1], depends_on=[ids[0]]),
        step_spec(name="C", step_id=ids[2], depends_on=[ids[0]]),
        step_spec(name="D", step_id=ids[3], depends_on=[ids[1], ids[2]]),
    ]
    template_id = create_template_row(database, steps=specs)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/4",
        json={"name": "汇合环节"},
    )
    assert response.status_code == 200
    assert response.json()["steps"][3]["depends_on"] == [str(ids[1]), str(ids[2])]


def test_find_cycle_returns_none_for_a_dag():
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    edges = {a: [b, c], b: [c], c: []}
    assert find_cycle(edges) is None


def test_find_cycle_returns_the_path_for_a_loop():
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    edges = {a: [c], b: [a], c: [b]}
    cycle = find_cycle(edges)
    assert cycle is not None
    assert cycle[0] == cycle[-1]
    assert set(cycle) == {a, b, c}


def test_cycle_body_lists_every_step_of_the_loop(api, database):
    template_id, ids = _chain(database, 3)
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/1",
        json={"depends_on": [str(ids[2])]},
    )
    assert response.status_code == 422
    cycle_steps = response.json()["cycle_steps"]
    assert len(cycle_steps) == 3
    assert all(set(item) == {"id", "seq", "name"} for item in cycle_steps)

