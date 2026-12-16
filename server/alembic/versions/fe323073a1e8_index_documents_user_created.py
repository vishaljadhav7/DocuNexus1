"""index documents on (user_id, created_at)

Revision ID: fe323073a1e8
Revises: 373a5b29a2d2
Create Date: 2026-12-16 10:00:00.000000

Serves the document list: WHERE user_id = :id ORDER BY created_at DESC LIMIT :n
The new index starts with user_id, so it also replaces the old single-column
index on user_id (lookups by user_id alone and the cascade from users still use it).
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'fe323073a1e8'
down_revision: Union[str, Sequence[str], None] = '373a5b29a2d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index('ix_documents_user_id_created_at',
                    'documents', ['user_id', 'created_at'], unique=False)
    op.drop_index('ix_documents_user_id', table_name='documents')


def downgrade() -> None:
    """Downgrade schema."""
    op.create_index('ix_documents_user_id', 'documents', ['user_id'], unique=False)
    op.drop_index('ix_documents_user_id_created_at', table_name='documents')