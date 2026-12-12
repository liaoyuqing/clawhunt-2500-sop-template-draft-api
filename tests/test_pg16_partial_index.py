"""PostgreSQL 16 evidence for the partial unique index behind seq resequencing.

These checks only mean something on the order's target database: PostgreSQL 16
is where `uq_sop_step_template_seq_active` is created with
`postgresql_where="deleted_at IS NULL"`, i.e. a *partial* unique index that only
covers live steps. The catalog assertions below (`pg_indexes`, `alembic_version`)
are PostgreSQL-specific, so the module skips itself unless the suite is pointed
at a server with `SOP_TEST_DATABASE_URL`.

Run (see README): `alembic upgrade head` then `pytest` with that variable set.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text

from app import service
from app.models import SopStep, utcnow
from app.seed import DEMO_ORG, DEMO_SITE_NORTH, demo_user_id
from tests.support import create_template_row, step_seqs

INDEX_NAME = "uq_sop_step_template_seq_active"
HEAD_REVISION = "0001_sop_templates"


@pytest.fixture()
def pg(database):
    """The shared database, but only when it really is PostgreSQL 16."""
    if database.dialect != "postgresql":
        pytest.skip("requires PostgreSQL 16: pg_indexes / partial unique index semantics")
    return database


def _indexdef(pg) -> str:
    with pg.engine.connect() as connection:
        return connection.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE schemaname = current_schema() AND indexname = :name"
            ),
            {"name": INDEX_NAME},
        ).scalar_one()


def _active_step(template_id: uuid.UUID, seq: int, name: str) -> SopStep:
    return SopStep(
        id=uuid.uuid4(),
        org_id=DEMO_ORG,
        site_id=DEMO_SITE_NORTH,
        template_id=template_id,
        seq=seq,
        name=name,
        exec_role="ops_supervisor",
        due_rule={"type": "relative", "offset_minutes": 30},
        condition_expr={"kind": "always"},
        depends_on=[],
        is_required=True,
        created_by=str(demo_user_id("ops_supervisor")),
    )


def test_schema_is_created_by_alembic_at_head(pg):
    with pg.engine.connect() as connection:
        revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert revision == HEAD_REVISION


def test_partial_unique_index_keeps_its_deleted_at_predicate(pg):
    indexdef = _indexdef(pg)
    assert "UNIQUE INDEX" in indexdef.upper()
    assert "deleted_at IS NULL" in indexdef


def test_soft_deleted_step_releases_its_seq_for_a_new_active_step(pg):
    template_id = create_template_row(pg, steps=3)
    with pg.session() as session:
        victim = session.scalars(
            select(SopStep).where(SopStep.template_id == template_id, SopStep.seq == 2)
        ).one()
        # Soft delete only: the row keeps seq = 2 and the index must stop seeing it.
        victim.deleted_at = utcnow()
        session.flush()
        session.add(_active_step(template_id, seq=2, name="复用 seq 2 的新步骤"))
        session.commit()

    with pg.session() as session:
        live = session.scalars(
            select(SopStep)
            .where(SopStep.template_id == template_id, SopStep.deleted_at.is_(None))
            .order_by(SopStep.seq)
        ).all()
    assert [row.seq for row in live] == [1, 2, 3]
    assert live[1].name == "复用 seq 2 的新步骤"


def test_two_phase_reorder_swaps_sequences_on_the_live_index(pg):
    template_id = create_template_row(pg, steps=4)
    with pg.session() as session:
        rows = list(
            session.scalars(
                select(SopStep)
                .where(SopStep.template_id == template_id, SopStep.deleted_at.is_(None))
                .order_by(SopStep.seq)
            ).all()
        )
        before = [row.name for row in rows]
        rows.reverse()
        service._write_step_order(session, rows)
        session.commit()

    with pg.session() as session:
        after = [
            row.name
            for row in session.scalars(
                select(SopStep)
                .where(SopStep.template_id == template_id, SopStep.deleted_at.is_(None))
                .order_by(SopStep.seq)
            ).all()
        ]
    assert step_seqs(pg, template_id) == [1, 2, 3, 4]
    assert after == list(reversed(before))
