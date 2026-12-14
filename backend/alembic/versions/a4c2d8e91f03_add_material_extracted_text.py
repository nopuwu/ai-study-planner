"""add_material_extracted_text

Revision ID: a4c2d8e91f03
Revises: fdc06570ffb7
Create Date: 2026-12-14 04:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a4c2d8e91f03"
down_revision: Union[str, Sequence[str], None] = "fdc06570ffb7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("materials", sa.Column("extracted_text", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("materials", "extracted_text")
