"""invoice import rows: pre_merge_snapshot_json

Revision ID: v2w3x4y5z6a7
Revises: u1v2w3x4y5z6
Create Date: 2026-12-11 00:40:00.000000
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision = "v2w3x4y5z6a7"
down_revision = "u1v2w3x4y5z6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "invoice_import_rows",
        sa.Column("pre_merge_snapshot_json", JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("invoice_import_rows", "pre_merge_snapshot_json")
