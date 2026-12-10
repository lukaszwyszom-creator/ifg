"""auditable legacy baseline for purchase notification sweep

Revision ID: w3x4y5z6a7b8
Revises: v2w3x4y5z6a7
Create Date: 2026-12-11 00:50:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

revision = "w3x4y5z6a7b8"
down_revision = "v2w3x4y5z6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "purchase_notification_baselines" not in inspector.get_table_names():
        op.create_table(
            "purchase_notification_baselines",
            sa.Column("invoice_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("reason", sa.String(length=64), nullable=False),
            sa.Column("source_task_id", sa.String(length=160), nullable=False),
            sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.ForeignKeyConstraint(["invoice_id"], ["invoices.id"]),
            sa.PrimaryKeyConstraint("invoice_id"),
        )
    session = Session(bind=bind)
    try:
        from app.services.purchase_notification_legacy_baseline import seed_legacy_baseline

        seed_legacy_baseline(session)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def downgrade() -> None:
    op.drop_table("purchase_notification_baselines")
