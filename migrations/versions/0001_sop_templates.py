"""sop templates, steps, role dictionary and the IAM stub"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_sop_templates"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sop_template",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("site_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("stage", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("owner_role", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("source_template_id", sa.Uuid(as_uuid=True)),
        sa.Column("description", sa.Text()),
    )
    op.create_index("ix_sop_template_org_id", "sop_template", ["org_id"])
    op.create_index("ix_sop_template_site_id", "sop_template", ["site_id"])
    op.create_index("ix_sop_template_status", "sop_template", ["status"])
    op.create_index("ix_sop_template_owner_role", "sop_template", ["owner_role"])

    op.create_table(
        "sop_step",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("site_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(64)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column(
            "template_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("sop_template.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("exec_role", sa.String(64), nullable=False),
        sa.Column("due_rule", sa.JSON(), nullable=False),
        sa.Column("condition_expr", sa.JSON(), nullable=False),
        sa.Column("depends_on", sa.JSON(), nullable=False),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_sop_step_org_id", "sop_step", ["org_id"])
    op.create_index("ix_sop_step_site_id", "sop_step", ["site_id"])
    op.create_index("ix_sop_step_exec_role", "sop_step", ["exec_role"])
    op.create_index(
        "uq_sop_step_template_seq_active",
        "sop_step",
        ["template_id", "seq"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "iam_role_dictionary",
        sa.Column("code", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("can_edit_sop", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "iam_user_stub",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("org_id", sa.String(64), nullable=False),
        sa.Column("site_id", sa.String(64), nullable=False),
        sa.Column("role_code", sa.String(32), nullable=False),
        sa.Column("display_name", sa.String(64), nullable=False),
    )
    op.create_index("ix_iam_user_stub_org_id", "iam_user_stub", ["org_id"])


def downgrade() -> None:
    op.drop_table("iam_user_stub")
    op.drop_table("iam_role_dictionary")
    op.drop_table("sop_step")
    op.drop_table("sop_template")
