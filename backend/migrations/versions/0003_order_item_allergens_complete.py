"""Preserve the allergens_complete flag in immutable order-item snapshots.

Revision ID: 0003_order_item_allergens_complete
Revises: 0002_confirmation_single_live
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_order_item_allergens_complete"
down_revision: Union[str, None] = "0002_confirmation_single_live"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Alembic's version table defaults to varchar(32); this revision ID is 34 chars.
    op.alter_column(
        "alembic_version",
        "version_num",
        existing_type=sa.String(length=32),
        type_=sa.String(length=64),
        existing_nullable=False,
    )
    # 0001 creates order_items from current ORM metadata, which already includes
    # allergens_complete. Only backfill legacy databases where the column is absent.
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("order_items")}
    if "allergens_complete" not in columns:
        # Backfill existing rows conservatively as false (unknown/incomplete),
        # never as verified-safe, then drop the temporary server default so the
        # schema matches the Python-side-only model default.
        op.add_column(
            "order_items",
            sa.Column(
                "allergens_complete",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
        )
        op.alter_column("order_items", "allergens_complete", server_default=None)


def downgrade() -> None:
    # allergens_complete is owned by 0001_initial; dropping it would break the
    # model contract. The alembic_version widening is retained (harmless).
    pass
