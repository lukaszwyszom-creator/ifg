"""ksef_source_fetch_attempts

Licznik nieudanych dociągań XML zakupów. Nie zmienia invoices ani rozrachunków.

Revision ID: r8s9t0u1v2w3
Revises: q7r8s9t0u1v2
Create Date: 2026-12-02 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "r8s9t0u1v2w3"
down_revision = "q7r8s9t0u1v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ksef_source_fetch_attempts",
        sa.Column("context_nip", sa.String(length=10), nullable=False),
        sa.Column("ksef_number", sa.String(length=64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=32), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("context_nip", "ksef_number"),
    )


def downgrade() -> None:
    op.drop_table("ksef_source_fetch_attempts")
