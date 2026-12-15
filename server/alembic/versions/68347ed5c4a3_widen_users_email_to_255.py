"""widen users.email to 255

Revision ID: 68347ed5c4a3
Revises: 5068cbb57fbf
Create Date: 2026-12-15 10:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '68347ed5c4a3'
down_revision: Union[str, Sequence[str], None] = '5068cbb57fbf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column('users', 'email',
               existing_type=sa.String(length=20),
               type_=sa.String(length=255),
               existing_nullable=False)


def downgrade() -> None:
    """Downgrade schema. Fails if any email longer than 20 characters exists."""
    op.alter_column('users', 'email',
               existing_type=sa.String(length=255),
               type_=sa.String(length=20),
               existing_nullable=False)