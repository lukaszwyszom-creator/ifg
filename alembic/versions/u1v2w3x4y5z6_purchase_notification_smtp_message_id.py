"""purchase notification smtp message id and idempotency key

Revision ID: u1v2w3x4y5z6
Revises: t0u1v2w3x4y5
Create Date: 2026-12-10 23:40:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "u1v2w3x4y5z6"
down_revision = "t0u1v2w3x4y5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "purchase_sync_notifications",
        sa.Column("smtp_message_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "purchase_sync_notifications",
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "uq_purchase_sync_notifications_idempotency_key",
        "purchase_sync_notifications",
        ["idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_purchase_sync_notifications_idempotency_key",
        table_name="purchase_sync_notifications",
    )
    op.drop_column("purchase_sync_notifications", "idempotency_key")
    op.drop_column("purchase_sync_notifications", "smtp_message_id")
