from __future__ import annotations

import uuid

import pytest

from app import service
from app.errors import ApiError
from app.models import SopTemplate
from tests.support import (
    create_template_row,
    raw_step_rows,
    step_ids,
    step_seqs,
    step_spec,
)


def _four(database, status: str = "draft"):
    ids = [uuid.uuid4() for _ in range(4)]
    specs = [
        step_spec(name=f"环节{index + 1}", step_id=step_id)
        for index, step_id in enumerate(ids)
    ]
    template_id = create_template_row(database, status=status, steps=specs)
    return template_id, ids


def test_reorder_resequences_seq_from_1_contiguously(api, database):
    template_id, ids = _four(database)
    response = api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(item) for item in reversed(ids)]},
    )
    assert response.status_code == 200, response.text
    steps = response.json()["steps"]
    assert [step["seq"] for step in steps] == [1, 2, 3, 4]
    assert [step["id"] for step in steps] == [str(item) for item in reversed(ids)]
    assert len({step["seq"] for step in steps}) == 4


def test_reorder_arbitrary_permutation(api, database):
    template_id, ids = _four(database)
    order = [ids[2], ids[0], ids[3], ids[1]]
    response = api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(item) for item in order]},
    )
    assert response.status_code == 200
    steps = response.json()["steps"]
    assert [step["id"] for step in steps] == [str(item) for item in order]
    assert [step["seq"] for step in steps] == [1, 2, 3, 4]


def test_reorder_persists_contiguous_seq_in_storage(api, database):
    template_id, ids = _four(database)
    api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(item) for item in reversed(ids)]},
    )
    seqs = step_seqs(database, template_id)
    assert seqs == [1, 2, 3, 4]
    raw = raw_step_rows(database, template_id)
    assert [row["seq"] for row in raw] == [1, 2, 3, 4]
    assert len(set(seqs)) == len(seqs)


def test_reorder_keeps_dependency_identity(api, database):
    ids = [uuid.uuid4() for _ in range(3)]
    specs = [
        step_spec(name="甲", step_id=ids[0]),
        step_spec(name="乙", step_id=ids[1], depends_on=[ids[0]]),
        step_spec(name="丙", step_id=ids[2], depends_on=[ids[1]]),
    ]
    template_id = create_template_row(database, steps=specs)
    api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(ids[2]), str(ids[0]), str(ids[1])]},
    )
    rows = {row["id"]: row for row in raw_step_rows(database, template_id)}
    assert rows[ids[1]]["depends_on"] == [str(ids[0])]
    assert rows[ids[2]]["depends_on"] == [str(ids[1])]
    assert rows[ids[0]]["seq"] == 2


def test_reorder_with_missing_step_returns_422(api, database):
    template_id, ids = _four(database)
    response = api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(item) for item in ids[:3]]},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "STEP_ORDER_MISMATCH"
    assert body["missing_step_ids"] == [str(ids[3])]


def test_reorder_with_duplicate_step_returns_422(api, database):
    template_id, ids = _four(database)
    response = api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(ids[0]), str(ids[0]), str(ids[1]), str(ids[2])]},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "STEP_ORDER_DUPLICATE"
    assert body["duplicates"] == [str(ids[0])]


def test_reorder_with_unknown_step_returns_422(api, database):
    template_id, ids = _four(database)
    stranger = uuid.uuid4()
    response = api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(ids[0]), str(ids[1]), str(ids[2]), str(stranger)]},
    )
    assert response.status_code == 422
    assert response.json()["unknown_step_ids"] == [str(stranger)]


def test_failed_reorder_does_not_change_seq(api, database):
    template_id, ids = _four(database)
    api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(ids[0]), str(ids[1]), str(ids[2])]},
    )
    assert step_seqs(database, template_id) == [1, 2, 3, 4]


def test_insert_step_at_position_shifts_and_resequences(api, database):
    template_id, ids = _four(database)
    response = api("ops_supervisor").post(
        f"/api/sop/templates/{template_id}/steps/2",
        json=step_spec(name="插入环节"),
    )
    assert response.status_code == 201, response.text
    steps = response.json()["steps"]
    assert [step["seq"] for step in steps] == [1, 2, 3, 4, 5]
    assert steps[1]["name"] == "插入环节"
    assert [step["id"] for step in steps[:1] + steps[2:]] == [str(item) for item in ids]


def test_insert_step_at_first_position(api, database):
    template_id, ids = _four(database)
    response = api("ops_supervisor").post(
        f"/api/sop/templates/{template_id}/steps/1",
        json=step_spec(name="开场环节"),
    )
    assert response.status_code == 201
    steps = response.json()["steps"]
    assert steps[0]["name"] == "开场环节"
    assert [step["seq"] for step in steps] == [1, 2, 3, 4, 5]


def test_insert_step_out_of_range_returns_422(api, database):
    template_id, _ids = _four(database)
    response = api("ops_supervisor").post(
        f"/api/sop/templates/{template_id}/steps/9",
        json=step_spec(name="越界环节"),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "STEP_POSITION_OUT_OF_RANGE"


def test_append_step_gets_next_seq(api, database):
    template_id, _ids = _four(database)
    response = api("ops_supervisor").post(
        f"/api/sop/templates/{template_id}/steps",
        json=step_spec(name="收尾环节"),
    )
    assert response.status_code == 201
    assert response.json()["steps"][-1]["seq"] == 5


def test_delete_middle_step_leaves_seq_contiguous(api, database):
    template_id, ids = _four(database)
    response = api("ops_supervisor").delete(f"/api/sop/templates/{template_id}/steps/2")
    assert response.status_code == 204
    detail = api("ops_supervisor").get(f"/api/sop/templates/{template_id}")
    steps = detail.json()["steps"]
    assert [step["seq"] for step in steps] == [1, 2, 3]
    assert [step["id"] for step in steps] == [str(ids[0]), str(ids[2]), str(ids[3])]
    assert step_seqs(database, template_id) == [1, 2, 3]


def test_delete_first_step_leaves_seq_contiguous(api, database):
    template_id, ids = _four(database)
    api("ops_supervisor").delete(f"/api/sop/templates/{template_id}/steps/1")
    steps = api("ops_supervisor").get(f"/api/sop/templates/{template_id}").json()["steps"]
    assert [step["seq"] for step in steps] == [1, 2, 3]
    assert [step["id"] for step in steps] == [str(ids[1]), str(ids[2]), str(ids[3])]


def test_delete_step_removes_it_from_other_dependencies(api, database):
    ids = [uuid.uuid4() for _ in range(3)]
    specs = [
        step_spec(name="甲", step_id=ids[0]),
        step_spec(name="乙", step_id=ids[1]),
        step_spec(name="丙", step_id=ids[2], depends_on=[ids[0], ids[1]]),
    ]
    template_id = create_template_row(database, steps=specs)
    api("ops_supervisor").delete(f"/api/sop/templates/{template_id}/steps/2")
    rows = {row["id"]: row for row in raw_step_rows(database, template_id)}
    assert rows[ids[2]]["depends_on"] == [str(ids[0])]
    assert rows[ids[2]]["seq"] == 2


def test_sequence_stays_contiguous_after_mixed_operations(api, database):
    template_id, ids = _four(database)
    api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(ids[3]), str(ids[2]), str(ids[1]), str(ids[0])]},
    )
    api("ops_supervisor").delete(f"/api/sop/templates/{template_id}/steps/1")
    api("ops_supervisor").post(
        f"/api/sop/templates/{template_id}/steps/2",
        json=step_spec(name="插入环节"),
    )
    steps = api("ops_supervisor").get(f"/api/sop/templates/{template_id}").json()["steps"]
    assert [step["seq"] for step in steps] == [1, 2, 3, 4]
    assert len({step["seq"] for step in steps}) == 4


def test_patch_step_addresses_the_new_seq_after_reorder(api, database):
    template_id, ids = _four(database)
    api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(item) for item in reversed(ids)]},
    )
    response = api("ops_supervisor").patch(
        f"/api/sop/templates/{template_id}/steps/1",
        json={"name": "现在的第一环节"},
    )
    assert response.status_code == 200
    steps = response.json()["steps"]
    assert steps[0]["id"] == str(ids[3])
    assert steps[0]["name"] == "现在的第一环节"


def test_publish_rejects_a_seq_gap(database):
    ids = [uuid.uuid4() for _ in range(3)]
    specs = [step_spec(name=f"环节{index}", step_id=step_id) for index, step_id in enumerate(ids)]
    template_id = create_template_row(database, steps=specs)
    with database.session() as session:
        rows = service.load_steps(session, template_id)
        rows[2].seq = 5
        session.flush()
        template = session.get(SopTemplate, template_id)
        with pytest.raises(ApiError) as info:
            service.publish_template(session, template)  # type: ignore[arg-type]
        session.rollback()
    assert info.value.status_code == 422
    codes = {item["code"] for item in info.value.extra["errors"]}
    assert "SEQ_NOT_CONTIGUOUS" in codes


def test_reorder_on_empty_template_returns_422(api, database):
    template_id = create_template_row(database, steps=0)
    response = api("ops_supervisor").put(
        f"/api/sop/templates/{template_id}/steps/order",
        json={"step_ids": [str(uuid.uuid4())]},
    )
    assert response.status_code == 422

