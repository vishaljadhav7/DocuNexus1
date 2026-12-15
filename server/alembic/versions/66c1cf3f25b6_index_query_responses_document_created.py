"""index query_responses on (document_id, created_at)

Revision ID: 66c1cf3f25b6
Revises: 68347ed5c4a3
Create Date: 2026-12-15 10:10:00.000000

Serves: WHERE document_id = :id ORDER BY created_at DESC
The new index starts with document_id, so it also replaces the old
single-column index on document_id.
"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '66c1cf3f25b6'
down_revision: Union[str, Sequence[str], None] = '68347ed5c4a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index('ix_query_responses_document_id_created_at',
                    'query_responses', ['document_id', 'created_at'], unique=False)
    op.drop_index('ix_query_responses_document_id', table_name='query_responses')


def downgrade() -> None:
    """Downgrade schema."""
    op.create_index('ix_query_responses_document_id',
                    'query_responses', ['document_id'], unique=False)
    op.drop_index('ix_query_responses_document_id_created_at', table_name='query_responses')