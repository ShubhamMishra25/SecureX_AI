"""index pseudonym_mappings for tenant+depseudonymize lookups

Revision ID: 0005
Revises: 0004
Create Date: 2026-08-16
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_pseudonym_mappings_tenant_pseudonym",
        "pseudonym_mappings",
        ["tenant_id", "pseudonym"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_pseudonym_mappings_tenant_pseudonym", table_name="pseudonym_mappings")