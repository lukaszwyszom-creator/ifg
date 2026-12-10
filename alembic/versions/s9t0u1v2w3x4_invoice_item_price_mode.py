"""invoice_items price_mode + unit_price_gross

Revision ID: s9t0u1v2w3x4
Revises: r8s9t0u1v2w3
Create Date: 2026-12-10

GWO-IFG-INVOICE-PRICE-MODE-INTEGRITY-0001

- price_mode: nullable (NULL = legacy / unknown — no unverified backfill)
- unit_price_gross: nullable source price for gross-mode lines
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "s9t0u1v2w3x4"
down_revision = "r8s9t0u1v2w3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "invoice_items",
        sa.Column("price_mode", sa.String(length=5), nullable=True),
    )
    op.add_column(
        "invoice_items",
        sa.Column("unit_price_gross", sa.Numeric(18, 4), nullable=True),
    )
    op.create_check_constraint(
        "ck_invoice_items_price_mode",
        "invoice_items",
        "price_mode IS NULL OR price_mode IN ('net', 'gross')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_invoice_items_price_mode", "invoice_items", type_="check")
    op.drop_column("invoice_items", "unit_price_gross")
    op.drop_column("invoice_items", "price_mode")
